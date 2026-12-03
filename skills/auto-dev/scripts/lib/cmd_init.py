"""autodev.py init — Phase 1's mechanical steps, in one call.

Usage:
    autodev.py init --repo <main checkout> --slug <slug> --task "<text>"
                    [--ticket KEY] [--ticket-url URL] [--ask "<restated ask>"]
                    [--ticket-text-file PATH]
                    [--profile <profile.yml>] [--profile-source "<text>"]
                    [--prefix feat] [--base BRANCH] [--security-doc PATH ...]
                    [--jira "<text>"]
                    [--assumption "<text>" ...] [--note "<text>" ...]
                    [--profile-origin FILE] [--max-wait SECONDS] [--json]
    autodev.py init --continue <worktree> [--profile <profile.yml>]
                    [--max-wait SECONDS] [--json]

`autodev.py next --repo <repo> --task "<task>"` runs this for the
orchestrator (it researches or finds the profile, then creates the run), and
`next --dir` runs `--continue` while setup is not done; call it directly only
outside a run the orchestrator drives.

`--ticket-text-file` names a file holding the ticket's summary and description
as read from the tracker; it is stored in state.json and given to the planner
verbatim as its task (without it, the planner gets --ask, else --task).

`--note` records a decision in the new run's WORK_LOG.md (repeatable), as
`autodev.py note` would. `--profile-origin` names a JSON file saying where the
profile came from, `{"kind": "saved", "path": <saved file>, "dropped":
[{"n": <check number>, "command": <command>}], "kept": [same], "lookups":
[{"result": <the lookup's next>, "seconds": <n>}]}` (the checks the user left
out or kept at the gate-check question, and setup's lookups, for
metrics.json), `{"kind": "draft"}` or
`{"kind": "override"}`; it is kept as `.auto-dev/profile-origin.json`, so a
failed setup is retried from the same profile (for kind `draft`, `--profile`
is kept as `.auto-dev/profile.yml`, the file to fix).

Does, in order, stopping at the first failure:
 1. Preflight: python3 >= 3.9, PyYAML, git, gh installed and signed in, and an
    `origin` that GitHub knows.
 2. Resolve the config: validate the profile (`--profile`, the saved or
    user-confirmed profile) and `<repo>/.auto-dev.yml` with validate-config.py,
    then apply the override over the profile. Without `--profile`, the override
    must set both `setup` and `gate`. The resolved gate must have a `test`
    check.
 3. Branches: base from `--base` (this run only), else the override's
    branches.base, else the repo's default branch; prefix from the override,
    else `--prefix` (default `feat`). The base must exist on origin: the run is
    cut from it, checked against it, and its PR opens and merges into it.
 4. `git fetch origin`, then `git worktree add ../<repo>-<slug> -b
    <prefix>/<slug> origin/<base>`.
    When `--repo` is a linked worktree (one `git worktree add` made) on a branch
    other than the base and the default branch, the run uses that worktree and
    its branch instead of making a new one. Its tree must be clean, and its HEAD must share history
    with origin/<base>; a detached HEAD gets the branch `<prefix>/<slug>` at the
    same commit. Commits it already holds past origin/<base> ship with the run.
    A linked worktree on the base or default branch gets a new worktree, as
    above. `INIT` then prints `adopted: yes` and, when the branch already holds
    commits past origin/<base>, `ahead: <n>`; the run never removes that
    worktree.
 5. Make `.auto-dev/` self-excluding (exclude-artifacts.py).
 6. Copy each `worktree_files` entry from the main checkout and check git ignores
    it. A listed file that isn't there is reported, not fatal; in a worktree the
    user made, a copy already there is kept.
 7. Write `.auto-dev/profile.md`, `state.json` and `WORK_LOG.md`.
 8. Run the profile's `setup` commands in the background, in order, logging to
    `.auto-dev/setup.log`, and wait up to `--max-wait` seconds (default 540, under
    the Bash tool's 10-minute limit). Still running: exit 3; call
    `init --continue <worktree>` to keep waiting.

If anything fails after step 4 and before setup starts, the worktree and its
branch are removed again, so the same command can run once the cause is fixed.
In a worktree the user made, `.auto-dev/` and a branch init created are
removed; the worktree and any `worktree_files` copied into it stay.

A failed setup leaves the run open (Phase 1 `held`); the user fixes the cause
and says `auto-dev continue`, and `next` runs setup again. `--continue` resumes a run
whose `init` already got to step 8: it keeps waiting while setup runs, and when
setup failed (or its runner died) it reads `setup` and `gate` again from
`.auto-dev.yml` and `--profile` (when given; otherwise the run's own setup and
gate stand in for the profile), then runs setup again. Re-running the first form
for a slug whose worktree already holds the same task's state.json keeps
waiting the same way.

Output: `INIT: <worktree>` with the branch, base and setup result;
`SETUP-RUNNING: …` (exit 3); or `STOP: <reason>` (exit 1).

Exit codes:
    0  ready: worktree created, state written, setup finished green
    1  stop and report: the reason is printed (gh missing or signed out, origin
       not on GitHub, invalid config, no test command in the gate, worktree
       path taken, the slug used by another task's run, a seeded file not
       gitignored, a setup command missing or failing, the setup runner dying;
       in a worktree the user made: uncommitted changes, another task's run or a
       stray .auto-dev/ there, origin/<base> missing, or a HEAD with no history
       in common with it)
    2  could not run (bad arguments, a helper script missing, the ticket text
       file unreadable) — not a pass
    3  setup is still running; call `init --continue <worktree>`
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import held_back, recipe
from . import state as st
from .output import CANNOT_RUN, Fail, emit
from .proc import CommandError, git, run

SCRIPTS = Path(__file__).resolve().parent.parent
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SETUP_LOG, SETUP_RESULT = "setup.log", "setup.json"
DEFAULTS = {"ci_timeout_minutes": 30, "iteration_budget": 4,
            "mutation_max": st.MUTATION_MAX,
            "mutation_standard_max": st.MUTATION_STANDARD_MAX}
EXIT_SETUP_RUNNING = 3
SETUP_HEADING = "## Setup — run in order, verbatim"
TEST_NOTES = "## Test notes"
STILL_ACTIVE = 259  # GetExitCodeProcess's code for a running process (Windows)
MIN_PYTHON = (3, 9)


def add_arguments(parser):
    parser.add_argument("--repo", default=".", help="the main checkout (default: .)")
    parser.add_argument("--slug", help="kebab-case name for the branch and worktree")
    parser.add_argument("--task", help="the task, one line")
    parser.add_argument("--ticket", help="Jira key, when there is a ticket")
    parser.add_argument("--ticket-url", help="the ticket's link")
    parser.add_argument("--ask", help="the task restated in 1-2 sentences")
    parser.add_argument("--ticket-text-file", metavar="PATH",
                        help="a file holding the ticket's summary and description, "
                             "given to the planner verbatim")
    parser.add_argument("--profile", help="the saved or confirmed profile (YAML)")
    parser.add_argument("--profile-source", default="",
                        help="where the profile came from, for profile.md")
    parser.add_argument("--prefix", default="feat", help="branch prefix default")
    parser.add_argument("--base", help="the branch to cut the run from and open its PR "
                        "into (over branches.base and the default branch)")
    parser.add_argument("--security-doc", action="append", default=[],
                        help="a security-directive path (repeatable); default: "
                             "security_docs in .auto-dev.yml, else SECURITY.md, "
                             ".github/SECURITY.md and docs/security/*.md")
    parser.add_argument("--jira", default="", help="Jira availability, for profile.md")
    parser.add_argument("--assumption", action="append", default=[],
                        help="an assumption for profile.md (repeatable)")
    parser.add_argument("--note", action="append", default=[],
                        help="a decision to record in WORK_LOG.md (repeatable)")
    parser.add_argument("--profile-origin", metavar="FILE",
                        help="JSON saying where the profile came from, kept as "
                             ".auto-dev/profile-origin.json")
    parser.add_argument("--max-wait", type=int, default=540,
                        help="seconds to wait for setup (default 540)")
    parser.add_argument("--continue", dest="cont", metavar="WORKTREE",
                        help="keep waiting on setup for this worktree, or run "
                             "it again after it failed")


def main(args):
    if args.cont:
        artifact_dir = Path(args.cont).resolve() / ".auto-dev"
        state = st.load(artifact_dir)
        if state["init"].get("setup") == "failed":
            # The user fixed the cause: read setup and gate again, then rerun.
            refresh_setup(artifact_dir, state, args.profile)
            state["init"]["setup"] = "pending"
            st.set_phase(state, 1, "in-progress", "")
            st.save(artifact_dir, state)
            return wait_for_setup(artifact_dir, state, args,
                                  start_setup(artifact_dir, state))
        return wait_for_setup(artifact_dir, state, args)
    for name in ("slug", "task"):
        if not getattr(args, name):
            raise Fail(f"--{name} is required (or pass --continue <worktree>)",
                       CANNOT_RUN, "ERROR")
    args.ticket_text = read_ticket_text(args.ticket_text_file)
    args.origin = read_origin(getattr(args, "profile_origin", None))
    if not SLUG_RE.match(args.slug):
        raise Fail(f"--slug {args.slug!r} must be lowercase words joined by "
                   "single hyphens", CANNOT_RUN, "ERROR")
    repo = repo_root(args.repo)
    current = linked_branch(repo)
    if current is not None:
        # A linked worktree: it may be the one the user made for this task.
        found = existing_run(Path(repo), args, adopted=True)
        if found is not None:
            return found
    else:
        found = existing_run(sibling(repo, args.slug), args)
        if found is not None:
            return found

    preflight(repo)
    config = resolve_config(repo, args.profile)
    default_branch = gh_default_branch(repo)
    branches = config.get("branches", {})
    base = getattr(args, "base", None) or branches.get("base") or default_branch
    prefix = branches.get("prefix") or args.prefix
    args.default_branch = default_branch
    if current is not None and current not in (base, default_branch):
        return adopt(repo, current, config, args, base, prefix)
    worktree = sibling(repo, args.slug)
    if current is not None:  # a linked worktree on a long-lived branch: as from main
        found = existing_run(worktree, args)
        if found is not None:
            return found
    git(repo, "fetch", "origin")
    check_base(repo, base, args)
    branch = f"{prefix}/{args.slug}"
    code, _, err = git(repo, "worktree", "add", str(worktree), "-b", branch,
                       f"origin/{base}", check=False)
    if code != 0:
        raise Fail(f"could not create the worktree: {err.strip()}")
    try:
        state = create_run(repo, worktree, branch, config, args, base=base,
                           prefix=prefix)
        runner = start_setup(worktree / ".auto-dev", state)
    except BaseException:
        remove_worktree(repo, worktree, branch)
        raise
    return wait_for_setup(worktree / ".auto-dev", state, args, runner)


def sibling(repo, slug):
    """Where a new worktree goes: `../<repo>-<slug>`."""
    return Path(repo).parent / f"{Path(repo).name}-{slug}"


def existing_run(worktree, args, adopted=False):
    """Keep waiting on the run already in `worktree` when it is this task's, or
    None when there is none. For a new worktree's path (not `adopted`), stops
    when anything else is there."""
    if (worktree / ".auto-dev" / st.STATE_FILE).exists():
        artifact_dir = worktree / ".auto-dev"
        state = st.load(artifact_dir)
        if same_task(state["task"], args):
            asked, base = getattr(args, "base", None), state["repo"].get("base")
            if asked and base and asked != base:
                raise Fail(f"this task's run in {worktree} is cut from {base}, and the "
                           f"base is fixed for a run: --base {asked} can't change it")
            return wait_for_setup(artifact_dir, state, args)
        other = state["task"].get("text", "")
        if adopted:
            raise Fail(f"{worktree} already holds another task's run ({other}); "
                       "finish it, or start this task from another worktree")
        raise Fail(f"slug {args.slug} is already used by another run ({other}); "
                   "pick another slug")
    if not adopted and worktree.exists():
        raise Fail(f"{worktree} already exists and holds no run this auto-dev can "
                   "continue; pick another "
                   "slug, or remove it")
    return None


def linked_branch(repo):
    """None when `repo` is the repo's main worktree; for a linked worktree (one
    `git worktree add` made), the branch it has checked out, or '' when its HEAD
    is detached."""
    git_dir, common = git(repo, "rev-parse", "--absolute-git-dir",
                          "--git-common-dir").strip().splitlines()
    if Path(repo, common).resolve() == Path(git_dir).resolve():
        return None
    code, out, _ = git(repo, "symbolic-ref", "-q", "--short", "HEAD", check=False)
    return out.strip() if code == 0 else ""


def main_worktree(repo):
    """The main worktree's path, or None when the repo is bare (it has none)."""
    out = git(repo, "worktree", "list", "--porcelain")
    first = out.split("\n\n", 1)[0].splitlines()
    if "bare" in first or not first[0].startswith("worktree "):
        return None
    return first[0][len("worktree "):]


def adopt(repo, current, config, args, base, prefix):
    """Run in the linked worktree `repo` the user made, instead of a new one.

    Its branch is the run's branch; a detached HEAD gets `<prefix>/<slug>` at
    the same commit, so no file changes. Uncommitted changes stop it: they would
    end up in the PR unchecked."""
    worktree = Path(repo)
    if (worktree / ".auto-dev").exists():
        raise Fail(f"{worktree / '.auto-dev'} exists but holds no run this auto-dev "
                   "can continue; remove it, then run init again")
    dirty = git(repo, "status", "--porcelain", "--untracked-files=all").strip()
    if dirty:
        raise Fail(f"{worktree} has uncommitted changes; commit or stash them, then "
                   "run init again:\n" + dirty[:500])
    git(repo, "fetch", "origin")
    check_base(repo, base, args)
    code, _, err = git(repo, "merge-base", f"origin/{base}", "HEAD", check=False)
    if code != 0:
        raise Fail(f"{worktree}'s HEAD shares no history with origin/{base}: "
                   f"{err.strip()}")
    branch, created = current, False
    if not branch:
        branch = f"{prefix}/{args.slug}"
        code, _, err = git(repo, "switch", "-q", "-c", branch, check=False)
        if code != 0:
            raise Fail(f"could not create branch {branch}: {err.strip()}")
        created = True
    try:
        state = create_run(repo, worktree, branch, config, args, base=base,
                           prefix=prefix, seed_from=main_worktree(repo))
        st.add_note(state, f"started in the worktree the user made ({worktree}), "
                    f"on branch {branch}" + (" (created at its detached HEAD)"
                                             if created else ""))
        ahead = git(repo, "rev-list", "--count", f"origin/{base}..HEAD").strip()
        # `adopted`: the worktree is the user's, so the run never removes it.
        state["repo"].update(adopted=True, ahead=int(ahead))
        if ahead != "0":
            st.add_note(state, f"{branch} already holds {ahead} commit(s) not on "
                        f"origin/{base}; they ship with this run")
        st.save(worktree / ".auto-dev", state)
        runner = start_setup(worktree / ".auto-dev", state)
    except BaseException:
        shutil.rmtree(worktree / ".auto-dev", ignore_errors=True)
        if created:
            git(repo, "switch", "-q", "--detach", check=False)
            git(repo, "branch", "-D", branch, check=False)
        raise
    return wait_for_setup(worktree / ".auto-dev", state, args, runner)


def read_ticket_text(path):
    if not path:
        return ""
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise Fail(f"cannot read --ticket-text-file {path}: {exc}", CANNOT_RUN,
                   "ERROR") from None
    if not text:
        raise Fail(f"--ticket-text-file {path} is empty", CANNOT_RUN, "ERROR")
    return text


ORIGIN_KINDS = ("saved", "draft", "override")
ORIGIN_FILE, RUN_PROFILE = "profile-origin.json", "profile.yml"


def read_origin(path):
    """--profile-origin's record, or None without it."""
    if not path:
        return None
    try:
        origin = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise Fail(f"cannot read --profile-origin {path}: {exc}", CANNOT_RUN,
                   "ERROR") from None
    if not isinstance(origin, dict) or origin.get("kind") not in ORIGIN_KINDS:
        raise Fail(f"--profile-origin {path} must be a JSON object whose kind is one of "
                   f"{', '.join(ORIGIN_KINDS)}", CANNOT_RUN, "ERROR")
    return origin


def same_task(task, args):
    """Whether --task (and --ticket, when given) name the run `task` holds."""
    if task.get("text", "").strip() != args.task.strip():
        return False
    return not args.ticket or task.get("ticket") == args.ticket


def remove_worktree(repo, worktree, branch):
    """Undo `git worktree add` after a later step failed (best effort)."""
    git(repo, "worktree", "remove", "--force", str(worktree), check=False)
    if worktree.exists():
        shutil.rmtree(worktree, ignore_errors=True)
        git(repo, "worktree", "prune", check=False)
    git(repo, "branch", "-D", branch, check=False)


def check_base(repo, base, args):
    """Refuse a base origin does not have, before a worktree is made, naming
    where it came from."""
    code, _, _ = git(repo, "rev-parse", "-q", "--verify", f"origin/{base}^{{commit}}",
                     check=False)
    if code != 0:
        if getattr(args, "base", None):
            where = "--base"
        elif base == getattr(args, "default_branch", None):
            where = "the repo's default branch"
        else:
            where = "branches.base in .auto-dev.yml"
        raise Fail(f"origin/{base} does not exist after `git fetch origin` (the base, "
                   f"from {where}): push the branch first, or name another")


def create_run(repo, worktree, branch, config, args, base, prefix, seed_from=None):
    """Steps 5-7: exclude .auto-dev/, seed files, write profile.md and state.
    Files are seeded from `seed_from` (default: `repo`)."""
    name = Path(repo).name
    artifact_dir = worktree / ".auto-dev"
    code, out, err = run([sys.executable, str(SCRIPTS / "exclude-artifacts.py"),
                          str(worktree)], check=False)
    if code != 0:
        raise Fail(f"exclude-artifacts.py exited {code}: {(err or out).strip()}",
                   CANNOT_RUN if code == 2 else 1)
    seeded, missing = seed_files(seed_from or repo, worktree,
                                 config.get("worktree_files", []))
    docs, missing_docs = security_docs(worktree, config, args.security_doc)

    settings = {
        "stack": config.get("stack", ""),
        "ci": config.get("ci") or detect_ci(worktree),
        "ci_timeout": config.get("ci_timeout_minutes", DEFAULTS["ci_timeout_minutes"]),
        "mutation_max": config.get("mutation", {}).get("max", DEFAULTS["mutation_max"]),
        "mutation_standard_max": config.get("mutation", {}).get(
            "standard_max", DEFAULTS["mutation_standard_max"]),
        "post_plan_gate": bool(config.get("gates", {}).get("post_plan", False)),
        # Asked before the first push; off: the draft PR opens unasked (5.0).
        "open_pr_gate": bool(config.get("gates", {}).get("open_pr", False)),
        "inline_comments": bool(config.get("pr_review", {}).get("inline_comments",
                                                                False)),
        "jira_states": config.get("jira", {}).get("states", {}),
        "security_docs": docs,
        # None: `next` uses its own default (CHECKPOINT_EVENTS)
        "checkpoint_events": config.get("checkpoint_events"),
        "test_notes": config.get("test_notes", ""),
        "setup": config.get("setup", []),
        "gate": config.get("gate", []),
        # false: `run --old-code` runs nothing (setup or the suite writes to a
        # shared service, which a second setup from the old code would disturb).
        "old_code_runs": config.get("old_code_runs", True) is not False,
        # false: the PR description shows no command line and no output of the
        # running app, only the way, the expectation and the exit code.
        "publish_app_output": config.get("publish_app_output", True) is not False,
        # An experiment, off unless set to true (lib/held_back.py).
        held_back.SETTING: config.get(held_back.SETTING) is True,
        # false: every follow-up job goes to a fresh spawn (6.0; cmd_next FOLLOW_UPS).
        "continue_workers": config.get("continue_workers", True) is not False,
        # Globs the risk re-check treats as sensitive (5.1); [] when none.
        "sensitive_paths": list(config.get("sensitive_paths") or []),
        # How to run the app (5.2): the recipe, `none` (turned off), or None.
        recipe.KEY: config.get(recipe.KEY),
        # How the repo writes a commit and a PR (5.3), each "" / {} / [] when the
        # profile recorded none: then a Conventional Commits subject, the
        # commit's subject as the PR's title, and the repo's default template.
        "commit_format": str(config.get("commit_format") or "").strip(),
        "pr_title_format": str(config.get("pr_title_format") or "").strip(),
        "pr_body": dict(config.get("pr_body") or {}),
        "pr_guidance": [str(p) for p in config.get("pr_guidance") or []],
    }
    task = {"text": args.task, "ticket": args.ticket or "none",
            "ticket_url": args.ticket_url or "", "ask": args.ask or args.task}
    if getattr(args, "ticket_text", ""):
        task["ticket_text"] = args.ticket_text
    repo_info = {"name": name, "main_checkout": repo, "base": base,
                 "prefix": prefix}
    if getattr(args, "default_branch", None):  # to tell a merge off it (Jira stays In Review)
        repo_info["default_branch"] = args.default_branch
    state = st.new_state(task, repo_info, worktree, branch, settings,
                         config.get("iteration_budget", DEFAULTS["iteration_budget"]))
    held_back.sweep(state)  # an earlier run in this worktree's place left its own
    st.set_phase(state, 1, "in-progress")
    if missing:
        st.add_note(state, "worktree_files not found in the main checkout: "
                    + ", ".join(missing))
    if missing_docs:
        st.add_note(state, "security_docs not found in the worktree: "
                    + ", ".join(missing_docs))
    for text in getattr(args, "note", None) or []:
        st.add_note(state, text)
    (artifact_dir / "profile.md").write_text(
        render_profile(state, config, args, seeded, missing, missing_docs),
        encoding="utf-8")
    origin = getattr(args, "origin", None)
    if origin is not None:
        # Where the profile came from: a failed setup is retried from it.
        (artifact_dir / ORIGIN_FILE).write_text(json.dumps(origin, indent=2) + "\n",
                                                encoding="utf-8")
        if origin["kind"] == "draft" and args.profile:
            shutil.copyfile(args.profile, artifact_dir / RUN_PROFILE)
    st.save(artifact_dir, state)
    return state


def repo_root(path):
    try:
        return git(str(Path(path).resolve()), "rev-parse", "--show-toplevel").strip()
    except CommandError as exc:
        raise Fail(f"{path} is not a git checkout: {exc}", CANNOT_RUN, "ERROR") from None


def preflight(repo):
    if sys.version_info[:2] < MIN_PYTHON:
        raise Fail("python3 3.9 or newer is required")
    try:
        import yaml  # noqa: F401
    except ImportError:
        raise Fail("PyYAML is not installed for this python3; install it (for "
                   "example `python3 -m pip install pyyaml`) and run again") from None
    if not shutil.which("gh"):
        raise Fail("gh is not installed; Phase 6 needs it to open and merge the PR")
    code, _, err = run(["gh", "auth", "status"], cwd=repo, check=False)
    if code != 0:
        raise Fail(f"gh is not signed in (`gh auth login`): {err.strip()[-300:]}")
    code, _, err = run(["gh", "repo", "view", "--json", "nameWithOwner"], cwd=repo,
                       check=False)
    if code != 0:
        raise Fail(f"origin is not a GitHub repo gh can see: {err.strip()[-300:]}")


def gh_default_branch(repo):
    _, out, _ = run(["gh", "repo", "view", "--json", "defaultBranchRef"], cwd=repo)
    try:
        return json.loads(out)["defaultBranchRef"]["name"]
    except (ValueError, KeyError, TypeError):
        raise Fail(f"gh did not return a default branch: {out[:200]}",
                   CANNOT_RUN, "ERROR") from None


def validate(path, profile):
    cmd = [sys.executable, str(SCRIPTS / "validate-config.py")]
    cmd += ["--profile", str(path)] if profile else [str(path)]
    code, out, err = run(cmd, check=False)
    if code == 1:
        raise Fail(f"{path} is invalid:\n{(err or out).strip()}")
    if code != 0:
        raise Fail(f"validate-config.py could not check {path} (exit {code}): "
                   f"{(err or out).strip()}", CANNOT_RUN, "ERROR")


def load_yaml(path):
    import yaml
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def resolve_config(repo, profile_path, fallback=None):
    """The profile (or `fallback`, a run's own setup and gate) under the
    override, key by key."""
    override_path = Path(repo) / ".auto-dev.yml"
    override = {}
    if override_path.exists():
        validate(override_path, profile=False)
        override = load_yaml(override_path)
    config = {}
    if profile_path:
        validate(Path(profile_path), profile=True)
        config.update(load_yaml(profile_path))
    elif fallback is not None:
        config.update(fallback)
    elif not (override.get("setup") and override.get("gate")):
        raise Fail("no profile: pass --profile <file> (the saved or confirmed "
                   "profile), or commit a .auto-dev.yml that sets setup and gate",
                   CANNOT_RUN, "ERROR")
    if recipe.KEY in override and not recipe.is_off(override[recipe.KEY]):
        # validate-config.py refuses it already; never run one from the repo.
        raise Fail(recipe.OVERRIDE_ONLY_OFF)
    config.update(override)  # the override wins, key by key
    if not any(check.get("kind") == "test" for check in config.get("gate", [])):
        raise Fail("the resolved quality gate has no test command; an empty gate "
                   "would pass by checking nothing")
    return config


def detect_ci(worktree):
    if (worktree / ".github" / "workflows").is_dir():
        return "github-actions"
    if (worktree / ".circleci" / "config.yml").exists():
        return "circleci"
    if (worktree / ".gitlab-ci.yml").exists():
        return "gitlab"
    return "none"


def seed_files(repo, worktree, files):
    seeded, missing = [], []
    for rel in files:
        source, target = Path(repo) / rel, worktree / rel
        # A worktree the user made may have it already: keep theirs.
        there = target.is_file()
        if not there and not source.is_file():
            missing.append(rel)
            continue
        # Check before copying, so a tracked file is never overwritten.
        code, _, _ = git(str(worktree), "check-ignore", "-q", "--", rel, check=False)
        if code != 0:
            raise Fail(f"worktree file {rel} is not gitignored; it would show in "
                       "the PR and could leak a secret. Ignore it, or drop it from "
                       "worktree_files")
        if not there:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        seeded.append(rel)
    return seeded, missing


def security_docs(worktree, config, given):
    """(the security directives, the listed ones not found in the worktree).

    An explicit list, from --security-doc or `security_docs` in .auto-dev.yml,
    is used as given (an empty one turns them off), less any path the worktree
    doesn't have; only without one are SECURITY.md, .github/SECURITY.md and
    docs/security/*.md looked for."""
    if given or "security_docs" in config:
        listed = list(given or config.get("security_docs") or [])
        missing = [p for p in listed if not (worktree / p).is_file()]
        return [p for p in listed if p not in missing], missing
    found = [rel for rel in ("SECURITY.md", ".github/SECURITY.md")
             if (worktree / rel).is_file()]
    found += sorted(str(p.relative_to(worktree))
                    for p in (worktree / "docs" / "security").glob("*.md"))
    return found, []


def symbol_lookup(config):
    lookup = config.get("symbol_lookup") or {}
    definition = lookup.get("definition", "")
    if not definition:
        return "`grep -n` — none in profile"
    tool = definition.split()[0]
    if not shutil.which(tool):
        return f"`grep -n` — `{tool}` not on PATH"
    return f"`{definition}` / `{lookup.get('references', '')}`"


def property_testing(config):
    """profile.md's Property testing line: the library the profile names, which
    the repo already depends on (auto-dev never installs one)."""
    library = str(config.get("property_testing") or "").strip()
    if library.lower() == "none":  # how .auto-dev.yml turns a profile's off
        return "none — `property_testing: none`"
    return f"`{library}`" if library else "none — none in profile"


def worktree_of(state):
    return state.get("worktree") or state["repo"]["main_checkout"]


def pr_lines(settings, worktree):
    """profile.md's lines on how the repo writes a commit and a PR: what the
    commit step and the PR description follow (references/ship.md)."""
    from .cmd_pr import VERIFICATION, find_template, guidance_paths
    body = settings.get("pr_body") or {}
    named = str(body.get("template") or "").strip()
    found = find_template(worktree, settings)
    if named and found is not None and found == Path(worktree) / named:
        template = f"`{named}`"
    else:
        template = (f"`{found.relative_to(worktree).as_posix()}` (the repo's default)"
                    if found is not None else "none") + (
            f" (`{named}` not found)" if named else "")
    sections = [str(h) for h in body.get("sections") or []]
    if found is None and sections:
        template += "; sections of the repo's recent PRs: " + ", ".join(sections)
    heading = str(body.get("evidence_heading") or "").strip()
    evidence = (f"`{heading}`" if heading else
                f"the template's testing section, else `{VERIFICATION}`")
    listed = [str(p) for p in settings.get("pr_guidance") or []]
    there = guidance_paths(settings, worktree)
    gone = [p for p in listed if p not in there]
    guidance = (", ".join(f"`{p}`" for p in there) or "none") + (
        f" (not found: {', '.join(gone)})" if gone else "")
    return [
        "- **Commit format:** " + (settings.get("commit_format") or
                                   "Conventional Commits — none in profile"),
        "- **PR title:** " + (settings.get("pr_title_format") or
                              "the commit's subject — none in profile"),
        f"- **PR body:** template {template}; the evidence under {evidence}",
        f"- **PR guidance:** {guidance}",
    ]


def sensitive_paths_text(settings):
    globs = settings.get("sensitive_paths") or []
    return ", ".join(f"`{g}`" for g in globs) or "none declared"


def security_line(docs, missing_docs, config, args):
    if docs:
        text = ", ".join(docs)
    elif args.security_doc or "security_docs" in config:
        text = "none — `security_docs` lists none the worktree has; repo coding rules only"
    else:
        text = "none found — repo coding rules only"
    return text + (f" (not found: {', '.join(missing_docs)})" if missing_docs else "")


def render_profile(state, config, args, seeded, missing, missing_docs=()):
    s, repo = state["settings"], state["repo"]
    standard = min(s["mutation_standard_max"], s["mutation_max"])
    mutation = (f"{s['mutation_max']} mutants in all, kept across the verifier's passes"
                + (f" ({standard} on a standard-risk run)" if standard else
                   " (off on a standard-risk run: `mutation.standard_max: 0`)")
                if s["mutation_max"] else "off (`mutation.max: 0`)")
    states = s["jira_states"]
    jira_map = " · ".join(f"{k} `{states.get(k, d)}`" for k, d in (
        ("in_progress", "In Progress"), ("in_review", "In Review"), ("done", "Done")))
    override = "validated" if (Path(repo["main_checkout"]) / ".auto-dev.yml").exists() \
        else "none"
    seeded_text = ", ".join(seeded) or "none"
    if missing:
        seeded_text += f" (not found: {', '.join(missing)})"
    lines = [
        "# Project profile", "",
        f"- **Stack:** {s['stack'] or '—'}",
        f"- **Profile:** {args.profile_source or (args.profile or '.auto-dev.yml')}",
        (f"- **Repo:** {repo['name']}   **CI:** {s['ci']}   **CI timeout:** "
         f"{s['ci_timeout']} min"),
        f"- **Base:** {repo['base']}   **Prefix:** {repo['prefix']}",
        f"- **Iteration budget:** {state['budget']['total']} per task",
        f"- **Mutation cap:** {mutation}",
        f"- **Worktree files seeded:** {seeded_text}",
        f"- **Symbol lookup:** {symbol_lookup(config)}",
        f"- **Property testing:** {property_testing(config)}",
        f"- **Run recipe:** {recipe.profile_line(config)}",
        "- **Old-code runs:** " + ("on" if s["old_code_runs"] else
                                      "off — `old_code_runs: false`"),
        "- **App output in the PR:** " + ("shown" if s["publish_app_output"] else
                                              "not shown — `publish_app_output: false`"),
        *pr_lines(s, worktree_of(state)),
        # Only on a run that holds checks back: every worker reads this file.
        *([f"- **Held-back checks:** {held_back.profile_line(config)}"]
          if config.get(held_back.SETTING) is True else []),
        f"- **Sensitive paths:** {sensitive_paths_text(s)}",
        f"- **`.auto-dev.yml`:** {override}",
        f"- **Post-plan gate:** {'on — gates.post_plan' if s['post_plan_gate'] else 'off'}",
        f"- **Open-the-PR gate:** {'on — gates.open_pr' if s.get('open_pr_gate') else 'off'}",
        "- **Security directives:** " + security_line(s["security_docs"], missing_docs,
                                                      config, args),
        f"- **Jira:** {args.jira or 'unavailable — no ticket'}",
        f"  {jira_map}", "",
        *setup_and_gate_lines(s),
        "", TEST_NOTES, config.get("test_notes", "") or "none", "",
        "## Assumptions",
    ]
    lines += [f"- {a}" for a in args.assumption] or ["none"]
    return "\n".join(lines) + "\n"


def setup_and_gate_lines(settings):
    """profile.md's Setup and Quality gate sections."""
    lines = [SETUP_HEADING]
    lines += [f"{i}. `{cmd}`" for i, cmd in enumerate(settings["setup"], 1)] or ["none"]
    lines += ["", "## Quality gate — run in order, verbatim (the Definition of Done)",
              ("The quality gate runs each non-test check whole with `autodev.py run "
               "gate <n> --dir <artifact dir>`, and a gate's one test check only on the "
               "change's tests when CI is watched: then CI is the one full run of the test "
               "suite. When CI isn't watched, or the gate has two or more test checks, the "
               "quality gate runs every check whole, test checks too. The coder runs only "
               "the test check `run test` uses, and only scoped, except in a correction "
               "after a quality gate that found a test check failing: its brief then gives "
               "that check its run line, its `--files` line when it has a `files` form, else "
               "whole; a "
               "test check the user signed off failing at a red-gate stop gets no run "
               "line. To run only some tests, use `autodev.py run test --dir <artifact dir>` "
               "with `--files <path> …` (its scoped form) or `--tests <id> …` (its test-ID "
               "form; one ID when the form holds `<test>`)."), "",
              "| # | kind | command | report | scoped form | test-ID form |",
              "|---|------|---------|--------|-------------|--------------|"]
    lines += [f"| {i} | {c.get('kind', '')} | `{c.get('command', '')}` | "
              f"`{c.get('report', '')}` | "
              + (f"`{c['files']}` | " if c.get("files") else "none | ")
              + test_id_cell(c)
              for i, c in enumerate(settings["gate"], 1)]
    return lines


def test_id_cell(check):
    """A check's test-ID form and its example, as profile.md's table shows them."""
    if not check.get("tests"):
        return "none |"
    example = check.get("tests_example")
    return f"`{check['tests']}`" + (f" (e.g. `{example}`)" if example else "") + " |"


def refresh_setup(artifact_dir, state, profile_path):
    """Before setup runs again: read setup and gate again from `.auto-dev.yml`
    and `--profile`, so the fix the failure message asked for takes effect."""
    settings = state["settings"]
    fallback = None if profile_path else {"setup": settings["setup"],
                                          "gate": settings["gate"]}
    config = resolve_config(state["repo"]["main_checkout"], profile_path, fallback)
    settings["setup"], settings["gate"] = config.get("setup", []), config.get("gate", [])
    profile_md = artifact_dir / "profile.md"
    try:
        text = profile_md.read_text(encoding="utf-8")
    except OSError:
        return
    start, end = text.find(SETUP_HEADING), text.find("\n" + TEST_NOTES)
    if start != -1 and end > start:
        text = text[:start] + "\n".join(setup_and_gate_lines(settings)) + "\n" + text[end:]
        profile_md.write_text(text, encoding="utf-8")


def start_setup(artifact_dir, state):
    """Run the setup commands detached, so a slow install outlives one Bash call.

    Records the runner's PID in state, so a later `--continue` can tell a
    runner that died from one still working. Returns the Popen object.
    """
    (artifact_dir / SETUP_RESULT).unlink(missing_ok=True)
    runner = [sys.executable, str(SCRIPTS / "autodev.py"), "_run-setup",
              str(artifact_dir)]
    with open(artifact_dir / SETUP_LOG, "w", encoding="utf-8") as log:
        proc = subprocess.Popen(runner, cwd=state["worktree"], stdout=log,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                start_new_session=True)
    state["init"]["setup_pid"] = proc.pid
    st.save(artifact_dir, state)
    return proc


def run_setup(artifact_dir):
    """The detached runner: each setup command in order, then setup.json.

    setup.json is written however the runner ends, so init never waits on a
    result that will not come.
    """
    artifact_dir = Path(artifact_dir)
    result = {"status": "failed", "failed_command": None, "exit_code": None}
    try:
        state = st.load(artifact_dir)
        result = {"status": "done", "failed_command": None, "exit_code": 0}
        for cmd in state["settings"]["setup"]:
            print(f"$ {cmd}", flush=True)
            code = subprocess.call(cmd, shell=True, cwd=state["worktree"])
            if code != 0:
                result = {"status": "failed", "failed_command": cmd, "exit_code": code}
                break
    except BaseException as exc:  # record it, whatever it is
        print(f"setup runner error: {exc!r}", flush=True)
        result = {"status": "failed", "failed_command": result.get("failed_command"),
                  "exit_code": None, "error": repr(exc)}
    finally:
        result["finished"] = st.now()
        tmp = artifact_dir / (SETUP_RESULT + ".tmp")
        tmp.write_text(json.dumps(result), encoding="utf-8")
        os.replace(tmp, artifact_dir / SETUP_RESULT)
    return 0 if result["status"] == "done" else 1


def runner_alive(pid, proc=None):
    """Whether the setup runner is still running; True when it can't be told."""
    if proc is not None:  # started by this process: poll() also reaps it
        return proc.poll() is None
    if not pid:
        return True
    if os.name == "nt":
        # os.kill(pid, 0) would terminate the process on Windows; ask instead.
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel32.GetLastError() != 87  # ERROR_INVALID_PARAMETER: no such pid
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return not ok or code.value == STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # it exists but belongs to someone else
        return True
    return True


RETRY = "say `auto-dev continue`: `next` runs setup again"


def setup_failed(artifact_dir, state, reason, message):
    """Record a failed setup and stop. The run stays open (Phase 1 held), so
    `resume` finds it and `next` runs setup again."""
    state["init"]["setup"] = "failed"
    st.set_phase(state, 1, "held", f"{reason}; fix it, then {RETRY}")
    st.save(artifact_dir, state)
    raise Fail(message)


def wait_for_setup(artifact_dir, state, args, proc=None):
    result_path = artifact_dir / SETUP_RESULT
    log = artifact_dir / SETUP_LOG
    cont = f"`autodev.py init --continue {state['worktree']}`"
    if state["init"].get("setup") == "done":
        return report_ready(state, args)
    pid = state["init"].get("setup_pid")
    deadline = time.monotonic() + max(args.max_wait, 0)
    alive = True
    while not result_path.exists() and time.monotonic() < deadline:
        alive = runner_alive(pid, proc)
        if not alive:
            break
        time.sleep(1)
    if not result_path.exists():
        if not alive or not runner_alive(pid, proc):
            if not result_path.exists():  # it may have finished just now
                setup_failed(artifact_dir, state, "setup runner died",
                             f"the setup runner stopped without a result; see {log}. "
                             f"Once the cause is fixed, {RETRY}")
        else:
            emit(args.json, "SETUP-RUNNING",
                 f"setup is still running (log: {log}); run {cont}",
                 worktree=state["worktree"])
            return EXIT_SETUP_RUNNING
    result = json.loads(result_path.read_text(encoding="utf-8"))
    if result["status"] != "done":
        cmd, code = result.get("failed_command"), result.get("exit_code")
        fix = (f"Fix the cause in {setup_source(artifact_dir, state)}, then {RETRY}")
        if result.get("error"):
            setup_failed(artifact_dir, state, "setup runner failed",
                         f"the setup runner failed: {result['error']}; see {log}. "
                         f"Once the cause is fixed, {RETRY}")
        if code == 127:
            setup_failed(artifact_dir, state, f"setup failed: `{cmd}` not found",
                         f"setup command `{cmd}` was not found (exit 127): the "
                         f"stack's toolchain is not installed. Install it, then {RETRY}; "
                         "do not drop gate checks")
        setup_failed(artifact_dir, state, f"setup failed: `{cmd}` exited {code}",
                     f"setup command `{cmd}` exited {code}; see {log}. {fix}")
    state["init"]["setup"] = "done"
    st.set_phase(state, 1, "done", "")
    st.save(artifact_dir, state)
    return report_ready(state, args)


def setup_source(artifact_dir, state):
    """The file a failed setup command is fixed in: the one the run's profile
    came from (profile-origin.json), else the profile or `.auto-dev.yml`."""
    override = Path(state["repo"]["main_checkout"]) / ".auto-dev.yml"
    try:
        origin = json.loads((artifact_dir / ORIGIN_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        origin = None
    if not isinstance(origin, dict):
        return f"the saved profile or {override}"
    if origin.get("kind") == "saved" and origin.get("path"):
        return f"the saved profile {origin['path']} (or {override}, which overrides it)"
    if origin.get("kind") == "draft":
        return (f"{artifact_dir / RUN_PROFILE}, the profile confirmed for this run "
                f"(or {override}, which overrides it)")
    return str(override)


def report_ready(state, args):
    emit(args.json, "INIT", state["worktree"], branch=state["branch"],
         base=state["repo"]["base"],
         artifact_dir=state["artifact_dir"], setup="done",
         ci=state["settings"]["ci"],
         adopted="yes" if state["repo"].get("adopted") else None,
         ahead=state["repo"].get("ahead") or None)
    return 0
