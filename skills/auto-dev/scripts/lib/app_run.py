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
     the process it watches (`app run`) ends, the app exits, or a SIGTERM
     (a stop asked for during steps 2 to 5 ends them at once: the app is
     stopped and the session ends not_started);
  7. stops the app: the recipe's `stop` command, then SIGTERM to the process
     group, then SIGKILL to what is left after the grace time; and runs
     `ready` again, which must fail within the grace time;
  8. notes the tree hash again.
It never ends with step 7 undone, whatever failed before it. A start command
that returns and leaves its process group empty is never signalled later:
the group's id may by then be another program's. The recipe's commands get
the default SIGINT, SIGHUP and SIGTERM, whatever the holder does with them.

POSIX only. The holder holds an exclusive `flock` on
evidence/running/holder.lock for as long as it lives, so "is a holder alive"
is "is that lock held", never a pid that another program may have got since.
A holder that died without stopping its app leaves a session that is not
`ended`: `settle` records it as `stop_failed`, with the process group to stop.

Everything it ran goes to <artifact-dir>/evidence/running/transcript.jsonl,
one JSON object per line, appended by the holder and by each `app do`:
    {"session": "s<k>", "at": <UTC time>, "step": <step>, "tree": <hash>,
     "command": <as run>, "exit": <code, null when it timed out>,
     "seconds": <n>, "output": <file with the whole output>, "tail": [<its
     last lines>], …}
`step` is one of tree, ready-before, seed, start, ready, sign-in, exercise,
stop, stopped, ready-after, end, restore. An `exercise` entry (one per `app
do`) adds `condition`, `expected` (written before the command ran, at
`expected_at`), `via`, `files` (what the command left in the condition's
evidence folder, evidence/running/<id>/, such as a screenshot) and `hashes`
(each such file's SHA-256 as the command left it). The `end`
entry closes a session: `outcome` (stopped, not_started, stop_failed,
tree_changed), `message` and `changed` (the files that differ).
"""

import hashlib
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import artifacts as art
from . import cmd_init, cmd_run, recipe
from . import state as st
from .output import CANNOT_RUN, Fail

try:
    import fcntl
except ImportError:  # not POSIX: `autodev.py app` reports NO_RECIPE there
    fcntl = None

SCRIPTS = Path(__file__).resolve().parent.parent
EV, RUNNING = "evidence", "running"
FILES = {"transcript": "transcript.jsonl", "session": "session.json", "args": "args.json",
         "lock": "holder.lock", "stop": "stop", "before": "tree-before.json",
         "log": "holder.log"}
ENDED, UP, STARTING, STOPPING = "ended", "up", "starting", "stopping"
OUTCOMES = ("stopped", "not_started", "stop_failed", "tree_changed")
HOLD, HOLD_MIN, HOLD_MAX = 900, 5, 3600  # seconds the app stays up with no `app down`
GRACE = 10         # seconds a process group gets after SIGTERM before SIGKILL
SEED_CAP = 600     # one seed command
STEP_CAP = 120     # one sign-in command, or the stop command
READY_TRY = 15     # one run of the readiness check
READY_POLL = 1
AFTER_STOP = 5     # seconds a killed group, or a passing readiness check, gets to go
STOP_BOUND = 600   # seconds after `app down` asked before a live holder is a failed stop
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
    """Whether a holder is alive: it holds the `flock` on the lock file. A
    leftover lock file, whatever pid it names, is no holder."""
    if fcntl is None:
        return False
    try:
        fd = os.open(str(path(ad, "lock")), os.O_RDWR)
    except OSError:
        return False  # no lock file: no `app up` ever ran here
    try:
        # A shared lock: two probes never take each other for a holder, and a
        # probe never keeps `start` from taking the exclusive one for long.
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError as exc:
        raise cannot_lock(ad, exc) from None
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def cannot_lock(ad, exc):
    """Only "would block" means a holder has the lock: anything else is a
    lock that can't be taken at all, which is could-not-run, never "busy"."""
    return Fail(f"{path(ad, 'lock')} can't be locked ({exc}): the filesystem under the "
                "artifact dir may not support `flock`, which `autodev.py app` needs to "
                "tell a live holder from a leftover file", CANNOT_RUN, "ERROR")


def next_session(ad):
    """A new session's id and folder: s<k>, numbered after every one there."""
    k = 1
    while True:
        try:
            (folder(ad) / f"s{k}").mkdir(parents=True)
            return f"s{k}"
        except FileExistsError:
            k += 1


def start(ad, opts, before):
    """Start the detached holder on `opts`, as a new session; False while
    another holds the lock (or a probe did, for a moment: try again), with
    nothing written. `before` is the tree's snapshot, saved for `app down`
    once the lock is taken, so a start that didn't happen overwrites none."""
    folder(ad).mkdir(parents=True, exist_ok=True)
    # The lock is taken here and handed to the holder with its file
    # descriptor, so there is no moment when a starting holder holds none.
    fd = os.open(str(path(ad, "lock")), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        except OSError as exc:
            raise cannot_lock(ad, exc) from None
        opts = {**opts, "id": next_session(ad)}
        path(ad, "before").write_text(json.dumps(before), encoding="utf-8")
        path(ad, "stop").unlink(missing_ok=True)
        path(ad, "args").write_text(json.dumps(opts), encoding="utf-8")
        write_session(ad, {"id": opts["id"], "state": STARTING, "started": now()})
        with open(path(ad, "log"), "w", encoding="utf-8") as log:
            subprocess.Popen([sys.executable, str(SCRIPTS / "autodev.py"), "_app-holder",
                              str(ad)], stdout=log, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True,
                             pass_fds=(fd,))
    finally:
        os.close(fd)  # the holder's copy keeps the lock until it exits
    return True


def settle(ad):
    """The newest session's record, with a session whose holder died before
    it ended recorded as a failed stop: what it started may still be running,
    and its process group is what the user is told to stop. None when no
    session was ever started."""
    session = read_session(ad)
    if session is None or session.get("state") == ENDED or holder_alive(ad):
        return session
    session = read_session(ad) or session  # it may have ended just now
    if session.get("state") == ENDED:
        return session
    message = ("the holder ended without stopping the app (its log: "
               f"{path(ad, 'log')}); what it started may still be running")
    session = {**session, "state": ENDED, "outcome": "stop_failed", "message": message,
               "died": True, "ended": now()}
    write_session(ad, session)
    append(ad, {"session": session.get("id"), "at": now(), "step": "end",
                "tree": session.get("tree"), "outcome": "stop_failed", "message": message,
                "changed": [], "pgid": session.get("pgid")})
    return session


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


def run_command(command, wt, out, cap, asked=None):
    """Run one of the recipe's commands in the worktree, in a session of its
    own, its output to `out`: (exit code or None when it ran past `cap`
    seconds, seconds). Everything it started is stopped when it ends. With
    `asked` (a function that says why the holder was asked to stop, or ""),
    a stop request ends it at once (NotStarted)."""
    began = time.monotonic()
    with open(out, "w", encoding="utf-8", errors="replace") as log:
        try:
            proc = subprocess.Popen(command, shell=True, cwd=wt, stdout=log,
                                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    start_new_session=True)
        except OSError as exc:
            log.write(f"could not start `{command}`: {exc}\n")
            return 127, 0.0
        try:
            while True:
                try:
                    code = proc.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() - began >= cap:
                        code = None
                        break
                    why = asked() if asked else ""
                    if why:
                        raise NotStarted(f"the app was stopped before it was ready: {why}"
                                         ) from None
        finally:
            cmd_run.stop(proc)
    return code, round(time.monotonic() - began, 1)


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
        # stopping: nothing cuts the stop short. group_gone: the start command
        # exited and left its group empty, so the group's id is never used again.
        self.stopping, self.group_gone = False, False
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

    def asked(self):
        """Why the holder was asked to stop, or "": `app down`, a SIGTERM, or
        the end of the `app run` call it watches. Never once it is stopping."""
        if self.stopping:
            return ""
        if path(self.ad, "stop").exists():
            return "`app down` asked"
        if Stop.asked:
            return "a signal asked the holder to stop"
        watch = self.opts.get("watch")
        if watch and not cmd_init.runner_alive(watch):
            return "the command that started it ended"
        return ""

    def step(self, step, command, cap, quiet=False):
        """Run one of the recipe's commands in the worktree; (exit code or None
        on a timeout, its output file)."""
        out = self.output(step)
        code, seconds = run_command(command, self.wt, out, cap, self.asked)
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
            code, _ = run_command(command, self.wt, out, max(1, min(READY_TRY, left)),
                                  self.asked)
            tries += 1
            why = until(code)
            if why or time.monotonic() - began >= cap or self.asked():
                break
            time.sleep(READY_POLL)
        self.log(step, command=command, exit=code, tries=tries, output=str(out),
                 seconds=round(time.monotonic() - began, 1), tail=tail_of(out))
        return code, out, why

    def exited(self):
        """The start command's exit code, or None while it runs. Once it has
        exited and its process group is empty, the group is gone for good."""
        code = self.proc.poll()
        if code is not None and not self.group_gone and not group_alive(self.proc.pid):
            self.group_gone = True
        return code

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
            exited = self.exited()
            if code == 0:
                return "ready"
            return "exited" if exited not in (None, 0) else ""

        code, out, why = self.ready("ready", cap, settled)
        if why == "ready":
            pass
        elif self.asked():
            raise NotStarted(f"the app was stopped before it was ready: {self.asked()}")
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
        detached = False
        while True:
            why = self.asked()
            if why:
                return why
            if time.monotonic() >= deadline:
                return (f"the hold time ({self.opts['hold']}s) passed with no `app down`")
            if self.proc is not None and self.exited() is not None and not detached:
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
        if self.exited() is not None and self.group_gone:
            how = (f"it had exited ({self.proc.returncode}) and left no process in its "
                   "group, which is never signalled after that")
        else:
            how = end_group(self.proc, self.opts["grace"])
        self.log("stopped", command=rec["start"], exit=self.proc.returncode, how=how,
                 output=str(self.start_log), tail=tail_of(self.start_log))
        notes.append(f"the start command's process group: {how}")
        if not self.group_gone and group_alive(self.proc.pid):
            failures.append(f"process group {self.proc.pid} still has a live process "
                            "after SIGKILL")
        code, _, _ = self.ready("ready-after", max(AFTER_STOP, self.opts["grace"]),
                                lambda c: "" if c == 0 else "down")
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
        except Fail as exc:  # a script that can't run
            blocker = str(exc)
        except Exception as exc:  # never skip the stop below
            blocker = f"{type(exc).__name__}: {exc}"
        finally:
            self.stopping = True  # nothing cuts the stop short
            try:
                # Said before the stop begins: an app being stopped is not up.
                self.save(state=STOPPING)
            except OSError:
                pass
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
                message = (f"{len(changed)} file(s) git tracks or would add changed "
                           "while the app was up")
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
    # Handlers, never SIG_IGN: an ignored signal stays ignored in every command
    # the holder starts, where a handled one goes back to its default.
    for name in ("SIGINT", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda _signum, _frame: None)
    signal.signal(signal.SIGTERM, Stop.handler)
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
    # The lock (an inherited descriptor) is released as this process exits.


# ---------------------------------------------------------------- the readers

def form_prefix(form):
    """The words of an exercise command before `<args>`: what every run of it
    starts with."""
    return form.split(cmd_run.ARGS_PLACEHOLDER)[0].strip()


def observations(ad, cid, rec, tree=None):
    """(the `exercise` entries that show condition `cid` exercised against the
    app recipe `rec` runs, oldest first; why the last one that does not, or
    ""). An entry counts when it ran to its end, on `tree` when one is given,
    its command is the recipe's for its way and its output file is in its
    session's folder; in a session the holder opened (its `tree` entry, and
    for a recipe with `start` a readiness check that passed, before it) and
    closed without the tree changing. This cross-checks what the script wrote;
    it cannot tell a transcript forged with all of that in place."""
    entries = transcript(ad)
    mine = [e for e in entries if e.get("step") == "exercise"
            and art.condition_id(str(e.get("condition"))) == art.condition_id(str(cid))]
    if not mine:
        return [], "`autodev.py app do` recorded no run for it"
    found, why = [], ""
    for entry in mine:
        sid = entry.get("session")
        session = [e for e in entries if e.get("session") == sid]
        before = session[:session.index(entry)]
        end = next((e for e in session if e.get("step") == "end"), None)
        form = (rec.get("exercise") or {}).get(str(entry.get("via")))
        output = Path(str(entry.get("output") or ""))
        if entry.get("exit") is None:
            why = "every `app do` run for it timed out"
        elif tree and entry.get("tree") != tree:
            why = f"its `app do` runs were on other code than tree {tree}"
        elif not any(e.get("step") == "tree" for e in before):
            why = f"session {sid} has no entry from `app up` before its run"
        elif "start" in rec and not any(e.get("step") == "ready" and e.get("exit") == 0
                                        for e in before):
            why = f"session {sid} shows no readiness check that passed before its run"
        elif not form or not str(entry.get("command") or "").startswith(form_prefix(form)):
            why = (f"its run's command is not the recipe's `{entry.get('via')}` command "
                   f"(`{form or 'none'}`)")
        elif not (isinstance(sid, str) and output.is_file()
                  and output.resolve().parent == (folder(ad) / sid).resolve()):
            why = f"its run's output file is not in {folder(ad) / str(sid)}/"
        elif end is None:
            why = "the app it ran against was never stopped: run `app down`"
        elif end.get("outcome") == "tree_changed":
            why = ("files in the tree changed while the app was up in that session, so "
                   "what ran was not the code as committed")
        else:
            found.append(entry)
    return found, why


def observed(ad, cid, rec, tree=None):
    """(True, "") when the transcript and the session's files show condition
    `cid` exercised against the app recipe `rec` runs (`observations` says
    what counts), else (False, why not)."""
    found, why = observations(ad, cid, rec, tree)
    return (True, "") if found else (False, why)


# What a picture starts with: a file is listed as a screenshot for the bytes
# it holds, never for its name.
IMAGE_SIGNATURES = ((b"\x89PNG\r\n\x1a\n", "PNG"), (b"\xff\xd8\xff", "JPEG"),
                    (b"GIF87a", "GIF"), (b"GIF89a", "GIF"), (b"BM", "BMP"))


def image_kind(head):
    """The kind of picture a file starting with the bytes `head` is, or None."""
    for signature, kind in IMAGE_SIGNATURES:
        if head.startswith(signature):
            return kind
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "WebP"
    return None


def evidence_files(ad, entry):
    """([{path, name, size, sha256, image}], [what is wrong]) for the files
    `exercise` entry `entry` says its command left in the condition's
    evidence folder (evidence/running/<id>/). A file counts only there and
    present: one that is gone or elsewhere is a problem, never left out
    quietly. An empty file is listed as one (size 0): the command left it so,
    and running it again would leave it so again. Read in chunks: a recording
    can be large."""
    home = art.condition_path(folder(ad), entry.get("condition") or "").resolve()
    files, problems = [], []
    for name in entry.get("files") or []:
        path = Path(str(name))
        if path.resolve().parent != home:
            problems.append(f"{path} is not in {home}/, where `app do` keeps a "
                            "condition's files")
            continue
        digest, size, head = hashlib.sha256(), 0, b""
        try:
            with open(path, "rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    head = head or chunk[:16]
                    size += len(chunk)
                    digest.update(chunk)
        except OSError:
            problems.append(f"{path} is gone")
            continue
        noted = (entry.get("hashes") or {}).get(str(path))
        if noted and noted != digest.hexdigest():
            # `app do` noted what the command left; this is no longer it.
            problems.append(f"{path} changed since `app do` listed it (its SHA-256 was "
                            f"{noted[:16]}…, and is {digest.hexdigest()[:16]}… now)")
            continue
        files.append({"path": str(path), "name": path.name, "size": size,
                      "sha256": digest.hexdigest(), "image": image_kind(head)})
    return files, problems


def file_hash(path):
    """The SHA-256 of the file at `path`, read in chunks; "" when it can't be read."""
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return ""
    return digest.hexdigest()


def output_lines(entry):
    """(the lines of the output file `exercise` entry `entry` names, what is
    wrong with it or ""). The file must still end with the lines the script
    noted when the command ended (`tail`). A command that printed nothing left
    an empty file, which is what its entry says too."""
    path = Path(str(entry.get("output") or ""))
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return [], f"{path} is gone"
    if "tail" not in entry:
        return lines, ""
    noted = [str(line) for line in entry.get("tail") or []]
    if noted and not lines:
        return lines, (f"{path} is empty, and the transcript noted {len(noted)} line(s) "
                       "of output")
    if (lines[-len(noted):] if noted else lines) != noted:
        return lines, f"{path} no longer ends with the lines the transcript noted"
    return lines, ""


def left_running(ad):
    """A line for the user when the newest session could not stop its app."""
    try:
        session = settle(ad)
    except Fail:  # the lock can't be read: nothing to say here
        return None
    if not session or session.get("outcome") != "stop_failed" or session.get("cleared"):
        return None
    return (f"The app the run recipe started may still be running: {session.get('message')}"
            + (f" (process group {session['pgid']})" if session.get("pgid") else "")
            + ". Stop it by hand.")


def kill_line(session):
    """How the user stops what a failed stop left, as one sentence."""
    pgid = session.get("pgid")
    return (f"Stop process group {pgid} (`kill -- -{shlex.quote(str(pgid))}`), then run "
            "`app up` again" if pgid else
            "Stop what the start command left running, then run `app up` again")
