"""The old code, for `autodev.py run gate|test --old-code`: a throwaway copy of
the commit the run's worktree was cut from, made in the system's temporary
folder, used for one command and removed, however the command ends.

The copy is made with an index of its own (`git read-tree` and `git
checkout-index` under GIT_INDEX_FILE), so the run's worktree, its index and
its branches do not change: no checkout, no stash, no worktree entry, no git
hook. The reviewer and the mutation run share the run's worktree while the
verifier probes, and never see the copy. A content filter the repository
configures does run as the files are written (one that fetches large files
downloads them, into the repository's own object store), within EXPORT_TIMEOUT.

Only the files are isolated; the environment is not. The profile's setup
commands and the probe's command run in the copy as the user, with the same
seeded env files as the worktree, so whatever they do outside the copy (create,
migrate or reset a database, start a container, install something globally)
happens again, from the old code, to the same resource the worktree uses. A
repo where that matters turns these runs off (`old_code_runs: false`), and
templates/instructions/verifier/old-code.md (step 7 of agents/verifier.md) tells
the verifier when to leave one out.

What the copy cannot do is a result, never an error: `NotRun` carries the
reason, and `run` saves it as `old code: could not run: <reason>`.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

from . import cmd_init
from .output import CANNOT_RUN, Fail

PREFIX = "auto-dev-old-code-"
OWNER = "owner.json"
NOT_RUN = 5  # `run`'s exit code for OLD_CODE_NOT_RUN
# A probe is one small run: the command's default time cap on the old code,
# and the cap on all the profile's setup commands together.
TIMEOUT, SETUP_TIMEOUT = 120, 120
EXPORT_TIMEOUT = 120  # each git step of the copy (a content filter can stall)
DETAIL = 20  # lines of a failed setup command's output kept with the reason
SEEDED_RE = re.compile(r"^- \*\*Worktree files seeded:\*\*\s*(.*)$", re.MULTILINE)
SETTING = "old_code_runs"  # state.settings: false turns these runs off
OFF = (f"runs on the old code are turned off for this repo (`{SETTING}: false` in "
       "its profile or .auto-dev.yml)")


class NotRun(Exception):
    """The command could not run on the old code; `detail` holds output lines
    that show why."""

    def __init__(self, reason, detail=()):
        super().__init__(reason)
        self.detail = list(detail)


def enabled(state):
    """Whether this run may run a command on the old code (the default; a
    state written before the setting existed has none)."""
    return state.get("settings", {}).get(SETTING, True) is not False


def remove(root):
    """Delete the folder; whether it is gone. Files a tool left read-only are
    made writable and tried once more; a link is never followed."""
    shutil.rmtree(root, ignore_errors=True)
    if not os.path.lexists(root):
        return True
    for folder, dirs, files in os.walk(root):
        for name in [folder, *(os.path.join(folder, n) for n in dirs + files)]:
            if not os.path.islink(name):
                try:
                    os.chmod(name, 0o700)
                except OSError:
                    pass
    shutil.rmtree(root, ignore_errors=True)
    return not os.path.lexists(root)


def inside(path, root):
    try:
        Path(os.path.realpath(path)).relative_to(os.path.realpath(root))
    except (OSError, ValueError):
        return False
    return True


def end_children(root, owner):
    """End what a killed run's commands left running in the copy, where it can
    be told they are that run's: each command `run` starts leads a process
    group of its own, and a group is ended only while its leader's working
    directory (read from /proc) is still inside the copy, so a process ID the
    system gave to something else since is never signalled."""
    if os.name == "nt" or not hasattr(os, "killpg"):
        return
    for pgid in owner.get("groups") or []:
        if isinstance(pgid, int) and pgid > 1 and inside(f"/proc/{pgid}/cwd", root):
            try:
                os.killpg(pgid, signal.SIGKILL)
            except OSError:
                pass


def sweep(ad):
    """Remove a copy an earlier `--old-code` run for this artifact dir left
    because it was killed before it could (its process is gone).

    A run killed outright (SIGKILL) cannot stop the setup or probe command it
    started, which may go on running in the copy. `end_children` ends it where
    the system shows it is still that command; elsewhere it runs on, in a
    folder that is deleted under it, until its own end or timeout."""
    mine = str(ad.resolve())
    try:
        found = [p for p in Path(tempfile.gettempdir()).iterdir()
                 if p.name.startswith(PREFIX) and p.is_dir() and not p.is_symlink()]
    except OSError:
        return
    for root in found:
        try:
            owner = json.loads((root / OWNER).read_text(encoding="utf-8"))
            pid = int(owner["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if owner.get("dir") == mine and not cmd_init.runner_alive(pid):
            end_children(root, owner)
            remove(root)


def cut_of(state, worktree):
    """The commit the worktree was cut from, as `verify prep` finds it."""
    from .cmd_work import cut_commit
    try:
        return cut_commit(str(worktree), state["repo"]["base"])
    except (Fail, KeyError, TypeError) as exc:
        raise NotRun(f"the commit the worktree was cut from was not found ({exc})") from None


def git_step(worktree, env, cut, *args):
    """One git command of the copy, reading the repository through an index of
    its own; its stdout."""
    try:
        done = subprocess.run(["git", "-C", str(worktree), *args], env=env,
                              capture_output=True, text=True, errors="replace",
                              stdin=subprocess.DEVNULL, check=False,
                              timeout=EXPORT_TIMEOUT)
    except OSError as exc:
        raise NotRun(f"git could not start to copy the old code: {exc}") from None
    except subprocess.TimeoutExpired:
        raise NotRun(f"git {args[0]} took more than {EXPORT_TIMEOUT}s to copy commit "
                     f"{cut[:12]} (a content filter the repository configures may be "
                     "fetching files)") from None
    if done.returncode != 0:
        said = (done.stderr or done.stdout).strip().splitlines()
        raise NotRun(f"git {args[0]} could not copy commit {cut[:12]}"
                     + (f": {said[-1]}" if said else ""))
    return done.stdout


def export(worktree, cut, root):
    """Write the files of commit `cut` to <root>/tree; the folder. A commit
    with a submodule is not copied: its folder would come out empty, and a
    probe failing on that would read as a change in behavior."""
    target = root / "tree"
    target.mkdir()
    env = {**os.environ, "GIT_INDEX_FILE": str(root / "index")}
    git_step(worktree, env, cut, "read-tree", cut)
    links = [entry.split("\t", 1)[-1] for entry in
             git_step(worktree, env, cut, "ls-files", "--stage", "-z").split("\0")
             if entry.startswith("160000 ")]
    if links:
        raise NotRun(f"the old code has a submodule ({', '.join(links[:3])}"
                     f"{', …' if len(links) > 3 else ''}), which the copy would leave "
                     "empty")
    git_step(worktree, env, cut, "checkout-index", "--all",
             f"--prefix={target.as_posix()}/")
    return target


def copy_probes(ad, worktree, target):
    """The verifier's probe files (<artifact-dir>/tmp/probes/), at the same
    path in the copy, so a command that names one finds it beside the old
    code. Nothing else of the artifact dir is copied."""
    try:
        rel = ad.resolve().relative_to(worktree.resolve())
    except ValueError:
        return
    probes = ad / "tmp" / "probes"
    if probes.is_dir() and not probes.is_symlink():
        shutil.copytree(probes, target / rel / "tmp" / "probes", symlinks=True)


def seed(ad, worktree, target):
    """Copy the files setup seeded into the run's worktree (profile.md's
    `Worktree files seeded` line: untracked files a suite needs), where the
    commit has none."""
    try:
        found = SEEDED_RE.search((ad / "profile.md").read_text(encoding="utf-8"))
    except OSError:
        return
    names = re.sub(r"\s*\(not found:.*\)\s*$", "", found.group(1)) if found else ""
    root = worktree.resolve()
    for rel in (n.strip() for n in names.split(",")):
        if not rel or rel == "none":
            continue
        source, dest = worktree / rel, target / rel
        try:
            source.resolve().relative_to(root)
            dest.parent.resolve().relative_to(target.resolve())
        except ValueError:
            continue
        if source.is_file() and not os.path.lexists(dest):
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)


def copy_env(root):
    """The environment of a command run in the copy. The copy is no git
    checkout, so git is told to stop looking at its root: a command there
    never acts on a repository the temporary folder happens to sit in."""
    ceilings = [str(root), os.path.realpath(root),
                os.environ.get("GIT_CEILING_DIRECTORIES", "")]
    return {**os.environ,
            "GIT_CEILING_DIRECTORIES": os.pathsep.join(dict.fromkeys(c for c in ceilings if c))}


def set_up(state, target, root, cap, execute):
    """Run the profile's setup commands in the copy, in order, within `cap`
    seconds in all."""
    left = float(cap)
    for i, cmd in enumerate(state.get("settings", {}).get("setup") or [], 1):
        log = root / f"setup-{i}.txt"
        code, seconds = execute(cmd, target, log, max(left, 1))
        if code == 0:
            left -= seconds
            continue
        tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-DETAIL:]
        if code not in (0, None):
            raise NotRun(f"the profile's setup command `{cmd}` exited {code} in the "
                         "copy of the old code", tail)
        raise NotRun(f"the profile's setup took more than {cap:g}s in the copy of the "
                     f"old code (at `{cmd}`): too slow to set up for a probe", tail)


def run(ad, state, worktree, command, files, path, timeout, setup_timeout=None):
    """Run `command` in a copy of the old code, saving its output to `path`.

    Returns (exit code or None on a timeout, seconds, note, reason): `note`
    says which commit was copied and that the copy is gone; `reason` is set
    when the command could not run there, and `path` then holds
    `old code: could not run: <reason>`.
    """
    from . import cmd_run
    cap = SETUP_TIMEOUT if setup_timeout is None else setup_timeout
    caught = [s for s in ("SIGTERM", "SIGHUP", "SIGINT") if hasattr(signal, s)
              and signal.getsignal(getattr(signal, s)) is not signal.SIG_IGN]
    old = {s: signal.signal(getattr(signal, s), cmd_run.on_signal) for s in caught}
    root, cut, code, seconds, reason, detail = None, "", None, 0.0, None, []
    owner = {"pid": os.getpid(), "dir": str(ad.resolve()), "groups": []}

    def execute(cmd, where, out, cap_):
        def started(pid):  # so a later sweep can end it if this run is killed
            owner["groups"].append(pid)
            try:
                (root / OWNER).write_text(json.dumps(owner), encoding="utf-8")
            except OSError:
                pass
        return cmd_run.execute(cmd, where, out, cap_, env=copy_env(root),
                               on_start=started)

    try:
        try:
            if not enabled(state):
                raise NotRun(OFF)
            sweep(ad)
            cut = cut_of(state, worktree)
            try:
                root = Path(tempfile.mkdtemp(prefix=PREFIX))
                (root / OWNER).write_text(json.dumps(owner), encoding="utf-8")
                target = export(worktree, cut, root)
                copy_probes(ad, worktree, target)
                seed(ad, worktree, target)
            except OSError as exc:
                raise NotRun(f"a copy of the old code could not be made: {exc}") from None
            missing = [rel for rel in cmd_run.relative_paths(worktree, files or [])
                       if not os.path.lexists(target / rel)]
            if missing:
                raise NotRun(f"{', '.join(missing)} does not exist in the old code")
            set_up(state, target, root, cap, execute)
            code, seconds = execute(command, target, path, timeout)
        except NotRun as exc:
            reason, detail = str(exc), exc.detail
        except cmd_run.Stopped as exc:
            raise Fail(f"the run on the old code was stopped by a {exc}; its copy is "
                       "removed", CANNOT_RUN, "ERROR") from None
        finally:
            for name in caught:  # a second signal can't cut the removal short
                signal.signal(getattr(signal, name), signal.SIG_IGN)
            gone = root is None or remove(root)
    finally:
        for name, handler in old.items():
            signal.signal(getattr(signal, name), handler)
    if reason:
        Path(path).write_text("\n".join([f"old code: could not run: {reason}", *detail])
                              + "\n", encoding="utf-8", errors="replace")
    if root is None:
        note = "the old code: no copy was made"
    else:
        note = f"the old code: a copy of commit {cut[:12]}, " + (
            "removed" if gone else f"which could not be removed: delete {root}")
    return code, seconds, note, reason
