"""autodev.py override — the user's way past a step that stopped the run.

Usage:
    autodev.py override fix --text "<the user's instruction>"
    autodev.py override approve
    autodev.py override retry [--text "<what the user changed>"]
    autodev.py override signoff --text "<why the user accepts it>"
    autodev.py override talk
    autodev.py override leave

A stop that can be overridden (a red quality gate, an impossible spec, a
check the tester and the code review disagree on, a worker that failed twice, a
commit or merge that failed, …) prints a QUESTION with its REPORT, and `next`
saves which step stopped in state.json. Each command here answers that
question; it is refused when `next` did not just stop on such a step.

    fix      The user said how to fix it. `next` spawns the fixer with their
             words, the instruction it acts on. Once it returns FIXED, the
             step that stopped runs again (no round), and whatever depends on
             what the fixer changed runs again too. A change the fix needs
             in the repo's tooling or another module, which the words did not
             name, the fixer makes and lists in its report (Beyond the
             instruction), and the ready-for-review gate shows it. A fixer
             whose fix needs a change to PLAN.md, an acceptance check, a
             dependency or CI the words did not ask for returns
             NEEDS_CONSENT: it changes nothing, and the stop's question then
             offers its proposal.
    approve  The user approved the fixer's proposal: the fixer runs again,
             told to do what it proposed. Its contract changes are shown with
             the proposal as their reason.
    retry    The user fixed the cause themselves: the step that stopped runs
             again (no round). Not at the budget stop, which adding rounds
             (`budget raise`) or a fix lifts.
    signoff  The user accepts the result and the run goes on as if the step
             had passed. Only where the stop offers it: never on a red CI run,
             a security criterion, or a mutation that may have left changes. It
             is named in WORK_LOG.md, the ready-for-review gate's summary and the
             PR body.
    talk     Records nothing: talk the stop through with the user, then run
             `next`, which asks the question again.
    leave    The run stays stopped: `next` reports the stop without the
             question for the rest of this session; a new session asks again.

Exit codes:
    0  recorded (talk: nothing to record)
    1  refused: `next` did not just stop on a step that can be overridden, a
       sign-off the stop does not offer, a retry at the budget stop, fix or
       signoff with no --text, or approve with no proposal to approve
    2  could not run (no state.json, unreadable)
"""

import hashlib
import re
import shutil
from pathlib import Path

from . import artifacts as art
from . import state as st
from .output import FAILED, Fail, emit

CHOICES = ("fix", "approve", "retry", "signoff", "talk", "leave")
# The artifacts a fixer may change with the user's consent, besides repo
# files: compared before and after it runs, and put back when it changes
# nothing on purpose (NEEDS_CONSENT, CANNOT_FIX) or fails.
WATCHED = ("PLAN.md", "acceptance")
FIX_DIR = "override"
# The fixer's report section for what it changed that the instruction did not
# ask for (the repo's tooling, another module): one "- `<path>` — <why>" line
# each, or `none`. It makes those itself, and the ready-for-review gate shows
# them; the rest needs the user's consent (NEEDS_CONSENT): PLAN.md, an
# acceptance check, a dependency or CI.
BEYOND = "Beyond the instruction"
BEYOND_RE = re.compile(r"^\s*[-*]\s+`([^`]+)`\s*(?:[—–:]|-{1,2})\s*(\S.*)$")
NONE_RE = re.compile(r"^\s*(?:[-*]\s+)?[`*_]*none[`*_]*\s*[.!]?\s*$", re.IGNORECASE)
# Dependency lock files by the names package managers give them: `*.lock`
# and `*.lockb`, `*-lock.json` and `*-lock.yaml`, `*.lockfile`, pinned
# requirement and constraint lists, and a few that are named otherwise.
# Stricter than the risk re-check's rule (cmd_next.LOCK_FILE_RE), which only
# leaves files out of a count: here a match makes the fixer ask first, so
# `src/lock.ts` must not match.
LOCKFILE_RE = re.compile(
    r"(\.lockb?|\.lockfile|-lock\.(json|ya?ml)|^go\.sum|^npm-shrinkwrap\.json"
    r"|^packages\.lock\.json|^Package\.resolved|^Cartfile\.resolved"
    r"|^\.terraform\.lock\.hcl|^(requirements|constraints)[\w.-]*\.txt)$", re.IGNORECASE)
# Dependency manifests, across stacks, by name: a change to one may add or
# change a dependency, or only a script in it (tooling), which no script can
# tell apart. So a manifest is never refused beyond the instruction; every
# one a fix changed is shown at the gates as a dependency manifest changed.
MANIFEST_NAMES = frozenset((
    "package.json", "deno.json", "deno.jsonc", "pyproject.toml", "setup.py", "setup.cfg",
    "Pipfile", "environment.yml", "environment.yaml", "go.mod", "Cargo.toml", "pom.xml",
    "build.gradle", "build.gradle.kts", "build.sbt", "Directory.Packages.props",
    "packages.config", "Gemfile", "mix.exs", "rebar.config", "composer.json",
    "Package.swift", "Podfile", "Cartfile", "pubspec.yaml", "deps.edn", "project.clj",
    "stack.yaml", "cpanfile", "DESCRIPTION", "Project.toml", "vcpkg.json",
    "conanfile.txt", "conanfile.py", "elm.json", "shard.yml", "dune-project"))
MANIFEST_RE = re.compile(r"\.(csproj|fsproj|vbproj|gemspec|cabal|opam|nimble)$", re.IGNORECASE)
# Where CI reads its configuration, in the CI systems auto-dev knows of: a
# change there needs the user's consent. CI_DIRS hold it anywhere under them;
# CI_FILES are root files, as `.yml` or `.yaml`; CI_NAMES match a file's name
# in any folder (`Jenkinsfile`, `Jenkinsfile.<x>`).
CI_DIRS = (".github/workflows/", ".github/actions/", ".gitlab/", ".circleci/",
           ".buildkite/", ".woodpecker/", ".semaphore/", ".tekton/", ".gitea/workflows/",
           ".forgejo/workflows/", ".azure-pipelines/", ".travis/")
CI_FILES = (".gitlab-ci", "azure-pipelines", ".travis", "bitbucket-pipelines", ".drone",
            "appveyor", ".appveyor", ".woodpecker", ".cirrus", "bitrise", "cloudbuild",
            "codemagic", "buildspec", ".gitpod", "wercker", ".codeship-steps",
            "codeship-services")
CI_NAMES = ("Jenkinsfile",)


def add_arguments(parser, name=None):
    parser.add_argument("--dir", default=".auto-dev", help="the run's .auto-dev/")
    parser.add_argument("choice", choices=CHOICES)
    parser.add_argument("--text", default="",
                        help="fix: the user's instruction; signoff: why they accept "
                             "it; retry: what they changed (optional)")


def load(args):
    try:
        return st.load(args.dir)
    except st.StateError as exc:
        raise Fail(str(exc), 2, "ERROR") from None


def fixes(state):
    return [o for o in state.get("overrides") or [] if o["choice"] == "fix"]


def latest(state):
    found = state.get("overrides") or []
    return found[-1] if found else None


def proposed(state):
    """The last fix, when it ended NEEDS_CONSENT on the stop the run is at now."""
    stop = state.get("stop")
    found = fixes(state)
    if not stop or not found or found[-1].get("status") != "proposed":
        return None
    return found[-1] if found[-1]["stop"].get("rule") == stop.get("rule") else None


def main(args):
    state = load(args)
    stop = state.get("stop")
    if not stop:
        raise Fail("`next` did not just stop on a step that can be overridden: run "
                   "`next` and answer the question its stop prints", FAILED, "REFUSED")
    choice, text = args.choice, args.text.strip()
    # What each code the user named (P3, C1) is, for the fixer's brief.
    from . import gate_view
    key = gate_view.answer_key(text, gate_view.stop_names(Path(args.dir), state))
    if choice == "talk":
        emit(args.json, "TALK", "nothing recorded: talk the stop through with the user "
             "(send a lookup for any fact about the code), then run `next`, which asks "
             "the question again")
        return 0
    if choice in ("fix", "signoff") and not text:
        what = "the user's instruction" if choice == "fix" else "why the user accepts it"
        raise Fail(f"override {choice} needs --text: {what}", FAILED, "REFUSED")
    if choice == "retry" and stop.get("kind") == "budget":
        raise Fail("the budget stop is lifted by adding rounds (`budget raise --by <n>`) "
                   "or by a fix: running the step again needs a round", FAILED, "REFUSED")
    if choice == "signoff" and not stop.get("signoff"):
        why = stop.get("no_signoff") or "it has no pass to accept"
        raise Fail(f"this stop can't be signed off: {why}", FAILED, "REFUSED")
    if choice == "approve":
        fix = proposed(state)
        if fix is None:
            raise Fail("no fixer proposal to approve at this stop", FAILED, "REFUSED")
        text = (f"{fix['text']}\nThe user approved the proposal in your report "
                f"{fix['report']} (its Proposal section): do what it proposes (and a "
                "tooling or other-module change it needs, listed under Beyond the "
                "instruction).")
        if args.text.strip():
            text += f"\nThe user added: {args.text.strip()}"
        key = {**(fix.get("key") or {}), **key}
        proposal = report_section(fix.get("report"), "Proposal")
    seq = st.seq(state)
    entry = {"k": len(state.get("overrides") or []) + 1, "choice": choice, "text": text,
             "stop": stop, "seq": seq, "at": st.now()}
    if key:
        entry["key"] = key
    for earlier in fixes(state):  # a new answer replaces a fix not yet settled
        if earlier.get("status") == "open":
            earlier["status"] = "dropped"
    label = stop.get("rule") or "the stop"
    if choice in ("fix", "approve"):
        entry["choice"], entry["status"] = "fix", "open"
        if choice == "approve":
            entry["approved"] = True
            if proposal:  # the reason its contract changes are shown with
                entry["proposal"] = proposal
        st.add_note(state, f"override at the stop ({label}): the user asked for a fix: "
                    f"{text.splitlines()[0]}")
        after = "run `next`: it spawns the fixer with the user's instruction"
    elif choice == "retry":
        apply_retry(state, stop.get("retry") or {}, seq)
        st.add_note(state, f"override at the stop ({label}): the user fixed the cause "
                    "and asked to run the step again" + (f": {text}" if text else ""))
        after = "run `next`: it runs the step that stopped again"
    elif choice == "signoff":
        apply_signoff(state, stop["signoff"], seq)
        st.add_note(state, f"override at the stop ({label}): the user signed off: {text}")
        after = "run `next`: the run goes on as if the step had passed"
    else:  # leave
        st.add_note(state, f"override at the stop ({label}): the user left the run stopped")
        after = "stop here and tell the user the worktree stays; a new session asks again"
    state.setdefault("overrides", []).append(entry)
    if choice != "leave":
        state.pop("stop", None)
        state.pop("stop_shown", None)  # the stop after this answer counts again
    st.save(args.dir, state)
    emit(args.json, "OVERRIDE", f"{entry['choice']}: {label}", after=after)
    return 0


# The stop a fix asked for at the ready-for-review gate stands in for: the run
# did not stop, the user named what to fix before the PR leaves draft.
GATE_FIX_RULE = "the user asked for fixes at the ready-for-review gate"


def gate_fix(state, text, seq, key=None):
    """Record the fix the user asked for at the ready-for-review gate (`gate
    ready fix`), as a fix at a stop records one: `next` spawns the fixer with
    their words, and once it fixed something, runs the quality gate, a commit
    and a review pass, then asks the gate again."""
    for earlier in fixes(state):  # a new answer replaces a fix not yet settled
        if earlier.get("status") == "open":
            earlier["status"] = "dropped"
    stop = {"kind": "ready-gate", "rule": GATE_FIX_RULE, "retry": {},
            "report": [("The run did not stop: at the ready-for-review gate, before the "
                        "draft PR is marked ready, the user named what to fix.")]}
    state.setdefault("overrides", []).append({
        "k": len(state.get("overrides") or []) + 1, "choice": "fix", "status": "open",
        "text": text, "stop": stop, "seq": seq, "at": st.now(), "gate": "ready",
        **({"key": key} if key else {})})
    st.add_note(state, "at the ready-for-review gate the user asked for a fix: "
                + text.strip().splitlines()[0])


def drop_gate_fix(state):
    """Drop a fix asked for at the ready-for-review gate that the fixer has not
    started settling: the user's later answer there replaces it."""
    for o in fixes(state):
        if o.get("gate") == "ready" and o.get("status") == "open":
            o["status"] = "dropped"


def gate_fix_result(state, after=0):
    """The last fix asked for at the ready-for-review gate since seq `after`
    that the fixer did not carry out (proposed, cannot, failed), or None."""
    found = [o for o in fixes(state) if o.get("gate") == "ready" and o["seq"] > after]
    if found and found[-1].get("status") in ("proposed", "cannot", "failed"):
        return found[-1]
    return None


# ---------------------------------------------------------------- applying

def log_entry(state, job):
    worker, n = job
    return next((e for e in state.get("log") or []
                 if e["worker"] == worker and e["n"] == n), None)


def set_aside(state, jobs, seq):
    """Hide recorded results from `next`, which then takes their step again.
    They stay in the log (recorded, never recorded twice)."""
    for job in jobs or []:
        entry = log_entry(state, job)
        if entry is not None:
            entry["aside"] = seq


def apply_retry(state, retry, seq):
    set_aside(state, retry.get("aside"), seq)
    p6 = state.setdefault("phase6", {})
    for key in retry.get("clear") or []:
        p6.pop(key, None)
    if retry.get("reopen"):
        for corr in p6.get("corrections") or []:
            if corr.get("spend_id") == retry["reopen"] and corr.get("closed"):
                corr["aside"] = seq
    if retry.get("lift"):
        lift(state, seq)
    if retry.get("verify"):  # the coder verifies again (cmd_next.reverify_step)
        p6["reverify"] = seq
    if retry.get("gate"):  # the quality gate runs again, whatever it found before
        for run in state.get("gate_runs") or []:
            run.setdefault("aside", seq)
        state.pop("gate_asked", None)
    if retry.get("base"):  # the gate on the untouched code is asked for again
        state.pop("base_gate_asked", None)
    if retry.get("oversized"):
        reopen_plan(state)


def lift(state, seq):
    """What `auto-dev continue` lifts, now: a worker that failed twice, never
    returned, or a result stale twice gets new tries."""
    for brief in state.get("briefs") or []:
        brief.pop("emitted", None)
    state["lifted_seq"] = seq


def reopen_plan(state):
    """An OVERSIZED run goes back to Phase 2: the planner runs again (retry), or
    the run goes on as FITS (sign-off, or a fix that narrowed PLAN.md)."""
    st.set_phase(state, 2, "in-progress", "")
    for number in (3, 4, 5, 6):
        st.set_phase(state, number, "pending", "")
    state["size"] = None


def apply_signoff(state, signoff, seq):
    set_aside(state, signoff.get("aside"), seq)
    rewrites = list(signoff.get("rewrites") or [])
    if signoff.get("rewrite"):
        rewrites.append(signoff["rewrite"])
    for rewrite in rewrites:
        entry = log_entry(state, rewrite[:2])
        if entry is not None:
            entry["signed_off"] = {"from": entry.get("next"), "seq": seq}
            entry["next"] = rewrite[2]
            entry["data"] = {**entry.get("data", {}), "next": rewrite[2],
                             **(rewrite[3] if len(rewrite) > 3 else {})}
    if signoff.get("drop"):
        state.setdefault("phase6", {}).setdefault("signed_off", []).append(signoff["drop"])
    if signoff.get("fits"):
        reopen_plan(state)
        state["size"] = "FITS"
        plan = log_entry(state, signoff["rewrite"][:2]) if signoff.get("rewrite") else None
        if state.get("high_risk") or (plan and str(
                plan.get("data", {}).get("risk", "")).strip().lower() == "high"):
            state["high_risk"] = True  # the plan's own tier: an OVERSIZED plan set none
            state["settings"]["post_plan_gate"] = True


def signed_off(state, spend_id):
    return spend_id in (state.get("phase6") or {}).get("signed_off", [])


def signed_reports(state):
    """The quality-gate reports (lint/<report>) the user signed off failing:
    while only these fail, the gate counts as green for the rest of the run."""
    return {r for o in state.get("overrides") or []
            if o["choice"] == "signoff" and o["stop"].get("kind") == "red-gate"
            for r in (o["stop"].get("signoff") or {}).get("reports") or []}


def base_answers(state):
    """{report: fix | signoff}: the user's answer for each check red on the
    untouched code (state.json's base_gate, `autodev.py quality-gate --base`),
    from `gate base`; the latest answer for a check counts. An answer given
    for an earlier base run counts only for a check that run's result was
    carried from. A Stop is never an answer here: it stops the run. A check
    that failed there only on the run's own files under .auto-dev/ is the
    coder's to fix (`fix`) without asking."""
    base = state.get("base_gate") or {}
    carried = base.get("carried") or {}
    out = {r: "fix" for r in base.get("scratch") or []}
    for g in state.get("gates") or []:
        if g.get("gate") != "base" or g.get("choice") not in ("fix", "signoff"):
            continue
        for report in g.get("reports") or []:
            if report in (base.get("failing") or []) and g.get("base") in (
                    base.get("seq"), carried.get(report)):
                out[report] = g["choice"]
    return out


def base_signed(state):
    """The checks the user signed off as already red on the base branch."""
    return {r for r, choice in base_answers(state).items() if choice == "signoff"}


def base_fixes(state):
    """The checks red on the untouched code that the coder fixes in this run:
    the user's choice, or failing there only on the run's own files."""
    return sorted(r for r, choice in base_answers(state).items() if choice == "fix")


def latest_gate_run(state):
    runs = [g for g in state.get("gate_runs") or [] if not g.get("aside")]
    return runs[-1] if runs else {}


def base_same(state, run=None):
    """The checks signed off as red on the base branch that gate run `run`
    (the latest one when None) fails only the way they failed there: every
    line of its output is one the base run's had (lib/base_gate.py)."""
    run = latest_gate_run(state) if run is None else run
    return base_signed(state) & set(run.get("base_same") or [])


def accepted_reports(state, run):
    """The failing reports of gate run `run` that don't block it: signed off at
    a red-gate stop, or signed off as red on the base branch and failing only
    the way they did there. One with new failures is red as usual."""
    return set(signed_reports(state)) | base_same(state, run)


def base_label(state):
    """How the PR and the gate name a check signed off as red before the
    change: on the base branch, or before this change when the run's branch
    already held commits of its own (an adopted worktree)."""
    if state["repo"].get("ahead"):
        return "red before this change, signed off"
    return "red on the base branch before this change, signed off"


# ---------------------------------------------------------------- the fixer's watch

def digests(ad):
    """{path under the artifact dir: sha256} of the artifacts a fix may change."""
    ad = Path(ad)
    out = {}
    for name in WATCHED:
        path = ad / name
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else (
            [path] if path.is_file() else [])
        for f in files:
            out[f.relative_to(ad).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def backup_dir(ad, n):
    return Path(ad) / FIX_DIR / f"fixer-{n}.before"


def save_artifacts(ad, n):
    """Copy the watched artifacts aside before fixer #n runs; their digests."""
    ad = Path(ad)
    folder = backup_dir(ad, n)
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for rel in digests(ad):
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ad / rel, target)
    return digests(ad)


def changed_artifacts(ad, before):
    now = digests(ad)
    return sorted(p for p in set(before) | set(now) if before.get(p) != now.get(p))


def put_back_artifacts(ad, n, paths):
    """Restore each changed artifact from the copy taken before fixer #n."""
    ad, folder = Path(ad), backup_dir(ad, n)
    for rel in paths:
        saved, target = folder / rel, Path(ad) / rel
        if saved.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(saved, target)
        elif target.exists():
            target.unlink()


# ---------------------------------------------------------------- reports

def summary_lines(state):
    """One line per sign-off and per fix made at a stop, for the gate
    summaries, the PR body and the final report."""
    out = []
    for o in state.get("overrides") or []:
        what = o["stop"].get("rule") or "a stop"
        first = (o.get("text") or "").splitlines()[0] if o.get("text") else ""
        if o["choice"] == "signoff":
            out.append(f"Signed off by the user at a stop ({what}): {first}")
        elif o["choice"] == "fix" and o.get("status") == "fixed":
            files = o.get("changed") or []
            where = ("at the ready-for-review gate" if o.get("gate") == "ready"
                     else f"at a stop ({what})")
            out.append(f"Fixed at the user's instruction {where}: {first}"
                       + (f" ({len(files)} file(s): {', '.join(files[:6])}"
                          f"{', …' if len(files) > 6 else ''})" if files else
                          " (no file changed)"))
        elif o["choice"] == "retry":
            out.append(f"Run again after the user fixed the cause at a stop ({what})"
                       + (f": {first}" if first else ""))
    return out


# ---------------------------------------------------------------- beyond the instruction

class ReportError(Exception):
    """A fixer report's section that can't be read as its template says."""


def report_section(path, name, width=300):
    """A fixer report's section `name` as one line, at most `width` characters;
    "" when there is none, or it says `none`."""
    try:
        text = Path(path).read_text(encoding="utf-8") if path else ""
    except OSError:
        return ""
    body = " ".join((art.find_section(text, name) or "").split())
    if body.strip("`*_ ").lower() in ("", "none"):
        return ""
    return body if len(body) <= width else body[:width - 1] + "…"


def clean_path(path):
    """A path as `record` and the gates compare it: `/` separators, no `./`."""
    p = path.strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def beyond(text):
    """The fixer report's `## Beyond the instruction` section: [{path, why}],
    [] when it says `none` (`- none`, `None.`). An indented line carries on
    the item above it. A missing or empty section, or an item that is not one
    path in backticks and why, raises ReportError: what the fixer did beyond
    the user's words is never read as nothing."""
    body = art.find_section(text, BEYOND)
    if body is None:
        raise ReportError(f"no `## {BEYOND}` section (write `none` in it when every "
                          "change you made is one the instruction asked for)")
    lines = [ln for ln in body.splitlines()
             if ln.strip() and not ln.strip().startswith("<!--")]
    if len(lines) == 1 and NONE_RE.match(lines[0]):
        return []
    if not lines:
        raise ReportError(f"`## {BEYOND}` is empty: write `none`, or one line per path")
    items = []
    for line in lines:
        if items and line[:1].isspace() and not re.match(r"\s*[-*]\s", line):
            items[-1] += " " + line.strip()  # a reason wrapped onto the next line
        else:
            items.append(line)
    out = []
    for item in items:
        m = BEYOND_RE.match(item)
        if m is None:
            raise ReportError(f"`## {BEYOND}` line \"{item.strip()}\" is not "
                              "\"- `<path>` — <what you changed, and why the fix needs "
                              "it>\", one path per line")
        out.append({"path": clean_path(m.group(1)), "why": " ".join(m.group(2).split())})
    return out


def lock_file(path):
    """Whether `path` is a dependency lock file, by the names package managers
    give them (LOCKFILE_RE): a source file that only has `lock` in its name
    (`src/lock.ts`) is not one."""
    return bool(LOCKFILE_RE.search(Path(path).name))


def ci_file(path):
    """Whether `path` (relative to the worktree) is CI's configuration:
    CI_DIRS, CI_FILES and CI_NAMES."""
    p = clean_path(path)
    name = p.rsplit("/", 1)[-1]
    if any(p.startswith(d) for d in CI_DIRS):
        return True
    if "/" not in p and any(p in (f"{f}.yml", f"{f}.yaml") for f in CI_FILES):
        return True
    return any(name == n or name.startswith(n + ".") for n in CI_NAMES)


def manifest_file(path):
    """Whether `path` is a dependency manifest (MANIFEST_NAMES, MANIFEST_RE)."""
    name = Path(path).name
    return name in MANIFEST_NAMES or bool(MANIFEST_RE.search(name))


def needs_consent(path, scratch=".auto-dev", checks=()):
    """Why a change to `path` (relative to the worktree) needs the user's
    consent, or None. The run's own files (PLAN.md, the acceptance checks'
    MANIFEST.md, its settings) and the acceptance check files are the
    contract; CI's configuration and a dependency lock file are the repo's
    CI and dependencies, and `.auto-dev.yml` runs commands in every run.
    Which line of a dependency manifest names a dependency is the stack's
    own, so the fixer is told about those, and only lock files are checked
    here."""
    p = clean_path(path)
    if p == scratch or p.startswith(scratch.rstrip("/") + "/"):
        return "it is one of the run's own files (PLAN.md, an acceptance check or a setting)"
    if p in checks:
        return "it is an acceptance check file"
    if p == ".auto-dev.yml":
        return "it is the repo's auto-dev configuration, which runs commands"
    if ci_file(p):
        return "it is the repo's CI configuration"
    if lock_file(p):
        return "it is a dependency lock file: the change changes a dependency"
    return None


def beyond_items(state, whose="your", live=None):
    """[(k, line)] for the gates (`whose` "your") and the PR body ("the
    user's"), each keyed by its fix's `k` and its path (`[k, path]`, what
    `beyond_seen` holds): each change a
    fixer made beyond the user's instruction, then each dependency manifest
    it changed and each change it made at their instruction to CI's
    configuration, a lock file or `.auto-dev.yml` (`consented`), which the
    script can't tell were asked for. With `live`
    (the paths the branch's change holds now), one no longer in it (put back
    since, by the user or a later fix) is left out."""
    out = []
    for o in fixes(state):
        if o.get("status") != "fixed":
            continue
        where = ("at the ready-for-review gate" if o.get("gate") == "ready"
                 else f"at a stop ({o['stop'].get('rule') or 'a stop'})")
        first = (o.get("text") or "").strip().splitlines()[0] if o.get("text") else ""
        made = [(b, f" beyond {whose} instruction") for b in o.get("beyond") or []] + [
            (b, "") for b in o.get("consented") or []]
        for b, how in made:
            if live is None or b.get("setting") or b["path"] in live:
                line = (f"The fixer changed `{b['path']}`{how} ({where}: \"{first}\"): "
                        f"{b['why']}")
                out.append(([o["k"], b["path"]], line))
    return out
