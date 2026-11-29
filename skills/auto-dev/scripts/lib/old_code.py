"""The old code, for `autodev.py run gate|test --old-code`: a throwaway copy of
the commit the run's worktree was cut from, made in the system's temporary
folder, used for one command and removed, however the command ends.

The copy is made with an index of its own (`git read-tree` and `git
checkout-index` under GIT_INDEX_FILE), so nothing in the run's worktree or
its repository changes: no checkout, no stash, no worktree entry, no hook.
The reviewer and the mutation run share the run's worktree while the verifier
probes, and never see the copy.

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
DETAIL = 20  # lines of a failed setup command's output kept with the reason
SEEDED_RE = re.compile(r"^- \*\*Worktree files seeded:\*\*\s*(.*)$", re.MULTILINE)


class NotRun(Exception):
    """The command could not run on the old code; `detail` holds output lines
    that show why."""

    def __init__(self, reason, detail=()):
        super().__init__(reason)
        self.detail = list(detail)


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


def sweep(ad):
    """Remove a copy an earlier `--old-code` run for this artifact dir left
    because it was killed before it could (its process is gone)."""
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
            remove(root)


def cut_of(state, worktree):
    """The commit the worktree was cut from, as `verify prep` finds it."""
    from .cmd_work import cut_commit
    try:
        return cut_commit(str(worktree), state["repo"]["base"])
    except (Fail, KeyError, TypeError) as exc:
        raise NotRun(f"the commit the worktree was cut from was not found ({exc})") from None


def export(worktree, cut, root):
    """Write the files of commit `cut` to <root>/tree; the folder."""
    target = root / "tree"
    target.mkdir()
    env = {**os.environ, "GIT_INDEX_FILE": str(root / "index")}
    for args in (("read-tree", cut),
                 ("checkout-index", "--all", f"--prefix={target.as_posix()}/")):
        try:
            done = subprocess.run(["git", "-C", str(worktree), *args], env=env,
                                  capture_output=True, text=True, errors="replace",
                                  stdin=subprocess.DEVNULL, check=False)
        except OSError as exc:
            raise NotRun(f"git could not start to copy the old code: {exc}") from None
        if done.returncode != 0:
            said = (done.stderr or done.stdout).strip().splitlines()
            raise NotRun(f"git {args[0]} could not copy commit {cut[:12]}"
                         + (f": {said[-1]}" if said else ""))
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
    try:
        try:
            sweep(ad)
            cut = cut_of(state, worktree)
            try:
                root = Path(tempfile.mkdtemp(prefix=PREFIX))
                (root / OWNER).write_text(json.dumps(
                    {"pid": os.getpid(), "dir": str(ad.resolve())}), encoding="utf-8")
                target = export(worktree, cut, root)
                copy_probes(ad, worktree, target)
                seed(ad, worktree, target)
            except OSError as exc:
                raise NotRun(f"a copy of the old code could not be made: {exc}") from None
            missing = [rel for rel in cmd_run.relative_paths(worktree, files or [])
                       if not os.path.lexists(target / rel)]
            if missing:
                raise NotRun(f"{', '.join(missing)} does not exist in the old code")
            set_up(state, target, root, cap, cmd_run.execute)
            code, seconds = cmd_run.execute(command, target, path, timeout)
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
    note = f"the old code: a copy of commit {cut[:12] or 'unknown'}, " + (
        "removed" if gone else f"which could not be removed: delete {root}")
    return code, seconds, note, reason
