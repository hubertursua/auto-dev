"""autodev.py review-build, and the gate summaries `next` asks with.

Each takes `--dir <artifact-dir>` (default `./.auto-dev`) and `--json`.

review-build [--pass <n>]
    The reviewer runs it once it has written review/pass-<n>/JUDGMENT.md
    (templates/JUDGMENT.md), its calls on its own findings (lib/judgment.py).
    It applies the rubric's fixed table: a finding that holds in a must-fix
    category is must-fix; one in an advisory category is advisory; one that
    doesn't hold is noise; a pre-existing one (on code the change didn't
    touch) is listed under `## Pre-existing`, for the ready-for-review gate,
    and never must-fix. It carries the earlier passes' rows, detail blocks,
    pre-existing findings and Passes rows forward (from the report as it
    stood before this pass, kept in review/pass-<n>/CODE_REVIEW.before.md,
    which `next` takes when it starts the pass), marks each earlier must-fix
    finding fixed or open as JUDGMENT.md says, writes the Tree line (the
    reviewer's tree when the code is unchanged, else `changed during the
    run`), the scope from the reviewer's brief, the counts and the overall
    confidence (Medium; Low when JUDGMENT.md's `Coverage:` line, or an
    earlier pass's, says the review was partial: a gap one pass could not
    cover stays, since a later pass reviews only its own scope), then
    CODE_REVIEW.md and
    review/pass-<n>/corrections.md (an entry per open must-fix finding: every
    one goes to the coder, a `contract` finding on a check or a condition
    too).
    Prints `BUILT` with `next:` (MUST_FIX or CLEAN) and `must_fix_open:`,
    the values for the reviewer's result.
    Exit: 0 built; 1 JUDGMENT.md can't be used (`MALFORMED`, a `problem:`
    line each; nothing is written); 2 no judgment or reviewer brief, or
    CODE_REVIEW.md already holds this pass with no snapshot from before it.

The gate summaries (post-plan, pr, ready, main)
    `next` builds one when it asks a gate: it checks the gate's
    preconditions, then shows the summary and asks the AskUserQuestion it
    prints.
    ready (the ready-for-review gate, on the draft PR once its reviews have
    settled): every report is fresh, one passing lint report per gate command
    (or skipped, for a test check the quality gate left to CI),
    no submodule holds uncommitted edits (`git submodule foreach` lists them);
    then the draft PR and its CI, first among the decisions each change to the
    contract and each question on it the run carried here (lib/questions.py:
    the planner's reading of a condition that reads two ways, a spec problem
    the reviewer raised that doesn't block the build), the acceptance block (which names each
    Unjustified integrity finding still open, for the user to decide, and
    each condition SPEC_EVAL.md's Level column
    marks not verified against the running system, with its reason, counts
    those checked against it, says so when the app the run recipe started
    could not be stopped, and names each behavior change no condition asked
    for that the coder's probes on the old code showed, for the user to
    confirm) and the
    two reviews (each pre-existing code finding listed: it never blocks),
    and one triage question per
    pre-existing security finding whose Verdict is `for the user`, most severe
    first (with more than three, the two most severe and one question for the
    rest, headed `Others`). Each answer is recorded with `mark triage-<ID or
    Others> --value separate|ignore`; a finding sent to a separate PR is listed
    in the PR body as a follow-up. When a review pass left findings open for
    want of a round (phase6.exhausted) and the PR is not marked ready, the
    summary says so, and `next` adds how the user gets rounds to fix it
    (`budget raise`, which clears that, so the next `next` starts the
    correction).
    pr (the open-the-PR gate, before the first push, only with `gates.open_pr`
    on): the same checks and summary, without the reviews, which have not run.
    main: the PR is open and not a draft, and every result was checked on its
    head commit.
    Each but post-plan also lists each deviation from the plan the coder
    recorded (deviations/coder-<n>.md), and each sign-off and fix made at a
    stop. The pr and ready gates list first, before any other decision, each
    change to the contract the diff against the sealed copy shows
    (lib/contract.py), with every reason given for it, for the user to
    accept, or have put back by answering Fix these first naming it (a
    comparison that can't be read is exit 2). The
    main gate lists one the ready-for-review gate showed under its checks, as
    seen there (state.json's contract_seen, saved when that gate is asked),
    and one made since as a decision, first.
    A precondition that fails is a stop (`STALE` when a result no longer
    matches the code, which `next` re-checks, `PRECONDITION` otherwise);
    check-fresh.py, `git submodule foreach` or gh that could not run is exit 2.

All exit 2 when they could not run — never a pass.
"""

import json
import re
import sys
from pathlib import Path

from . import appeared, contract, gate_view, overrides
from . import artifacts as art
from . import questions as cq
from . import state as st
from .cmd_ship import check_fresh
from .output import CANNOT_RUN, FAILED, Fail, emit
from .proc import git, run

SCRIPTS = Path(__file__).resolve().parent.parent
GATE_OPTIONS = {
    "post-plan": ["Approve & build", "Revise plan (tell me what to change)", "Stop"],
    "pr": ["Open PR", "Hold (don't push yet)", "Stop"],
    "ready": ["Mark ready for review", "Fix these first (say what)",
              "Hold (keep it a draft)", "Stop"],
    "main": ["Merge PR into <base>", "Hold", "Stop"],
}
def gate_options(state, gate):
    """The answers `gate` offers in `state`: GATE_OPTIONS[gate], at most four
    (AskUserQuestion's limit). Rounds to fix what a pass left open at the
    ready gate are asked for in the user's own words (`budget raise`), not as
    an answer of their own."""
    return [merge_label(state) if o == GATE_OPTIONS["main"][0] else o
            for o in GATE_OPTIONS[gate]]

def merge_label(state):
    """The main gate's merge answer, naming the branch the PR merges into."""
    return f"Merge PR into {((state or {}).get('repo') or {}).get('base') or 'its base'}"


# A pre-existing security finding's triage answers, and the value `mark
# triage-<id>` records for each.
TRIAGE_VALUES = {"Separate PR (note it as a follow-up)": "separate", "Ignore it": "ignore"}
TRIAGE = list(TRIAGE_VALUES)


def add_arguments(parser, name):
    parser.add_argument("--dir", default=".auto-dev", help="the run's .auto-dev/")
    if name == "review-build":
        parser.add_argument("--pass", dest="pass_n", type=int,
                            help="the pass (default: the run's current pass)")


def wrap(fn):
    def run_it(args):
        try:
            return fn(args)
        except art.ArtifactError as exc:
            missing = "does not exist" in str(exc) or "cannot read" in str(exc)
            raise Fail(str(exc), CANNOT_RUN if missing else FAILED,
                       "ERROR" if missing else "MALFORMED") from None
        except st.StateError as exc:
            raise Fail(str(exc), CANNOT_RUN, "ERROR") from None
    return run_it


# ---------------------------------------------------------------- corrections

def detail_line(block, key):
    """The non-empty value of a `<key>: <value>` line in a finding's block, or None."""
    match = re.search(rf"^[ \t]*{key}:[ \t]*(\S.*)$", block, re.MULTILINE)
    return match.group(1).strip() if match else None


def add_corrections(text, path, ids):
    """Append each new must-fix finding's Required change to corrections.md.

    Each entry also carries the finding's Where, Now (its Trigger path) and
    Test lines, when it has them."""
    if not ids:
        return
    entries = []
    for fid in ids:
        found = re.search(rf"^### {re.escape(fid)}\b.*?(?=^### |^## |\Z)", text,
                          re.MULTILINE | re.DOTALL)
        block = found.group(0) if found else ""
        change = detail_line(block, "Required change")
        if not change:
            raise art.ArtifactError(f"CODE_REVIEW.md: {fid} has no `Required change:` "
                                    "line under its heading")
        lines = [f"{fid}: {change}"]
        for label, value in (("Where", detail_line(block, "Where")),
                             ("Now", detail_line(block, "Trigger path")),
                             ("Test", detail_line(block, "Test"))):
            if value:
                lines.append(f"   {label}: {value}")
        entries.append("\n".join(lines))
    existing = path.read_text(encoding="utf-8") if path.exists() else "# Required changes\n"
    existing = re.sub(r"^[ \t]*None\.[ \t]*$", "", existing,
                      flags=re.MULTILINE).rstrip() + "\n"
    count = len(re.findall(r"^[ \t]*\d+\. ", existing, re.MULTILINE))
    for i, entry in enumerate(entries, count + 1):
        existing += f"{i}. {entry}\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(existing, encoding="utf-8")


def print_tree(wt):
    code, out, err = run([sys.executable, str(SCRIPTS / "check-fresh.py"),
                          "--print-tree", wt], check=False)
    if code != 0:
        raise Fail(f"check-fresh.py --print-tree failed: {err.strip()}", CANNOT_RUN, "ERROR")
    return out.strip()


# ---------------------------------------------------------------- the gate summaries

def question(header, text, options):
    return {"question": text, "header": header, "multiSelect": False,
            "options": [{"label": o, "description": ""} for o in options]}


def post_plan_summary(state, ad, args):
    """The plan, before any check is written: the tester writes them from the
    plan the user approves here. Laid out for a person (lib/gate_view.py): what
    will be true when it is done, the decisions the plan made for them, its
    scope and risk; the rest of PLAN.md is for the workers."""
    view = gate_view.View()
    view.known = gate_view.names(ad, state)
    view.hint = gate_view.first_gate(state)
    conditions = art.spec_conditions(ad / "PLAN.md")
    view.defined = {c["id"] for c in conditions}  # listed with their words above
    facts = gate_view.plan_facts(ad)
    view.header += [f"Task: {state['task'].get('text', '')}",
                    f"What will be true when it's done ({len(conditions)}):"]
    view.header += [f"  {c['id']}  {c['text']}" + ("  [security]" if art.is_security(c["id"])
                                                   else "")
                    for c in conditions]
    for assumption in facts["assumptions"]:
        view.decide(f"Assumption the plan made for you: {assumption}")
    risk = "high" if state.get("high_risk") else "standard"
    view.checks.append(f"Risk: {risk}" + (f" — {facts['risk_why']}" if facts["risk_why"]
                                          else ""))
    if facts["size"]:
        view.checks.append(f"Size: {facts['size']}")
    if facts["files"]:
        view.checks.append(f"Files ({len(facts['files'])}):")
        view.checks += [f"  {gate_view.short(f)}" for f in facts["files"][:12]]
        if len(facts["files"]) > 12:
            view.checks.append(f"  … and {len(facts['files']) - 12} more")
    view.checks.append(f"Migrations / config: {facts['migrations'] or 'none'}")
    view.details.append(f"the full plan, written for the workers (you don't need to "
                        f"read it): {ad / 'PLAN.md'}")
    view.notes.append("To change anything, answer \"Revise plan\" and say what in your "
                      "own words.")
    return view.lines(after_build=False), [], view.codes()


def acceptance_block(ad, state=None, view=None, names=None):
    """SPEC_EVAL.md's verdicts for a gate: a summary line and each condition not
    met in full under Checks, each condition not checked against the running
    system as an N item, and what the user must confirm (a behavior change no
    condition asked for, an app left running, what the coder left
    unresolved) as a D item. The view's key names each condition. Returns
    the view's lines when no view is given."""
    from .cmd_pr import unverified
    own = view is None
    view = view or gate_view.View()
    if names is None:
        view.known.update(gate_view.plan_names(ad))
    ev = art.spec_eval(ad / "SPEC_EVAL.md")
    verdicts, tiers = {}, {}
    named, running = [], 0
    # Published without its evidence at the user's decision: never counted as
    # checked against the running system.
    waived = unverified(state, ad) if state else set()
    for row in ev["rows"]:
        verdict, tier = row["Verdict"].strip().lower(), row["Tier"].strip()
        cid = row["#"].strip()
        who = cid
        verdicts[verdict] = verdicts.get(verdict, 0) + 1
        level = art.verified_level(row.get("Level", ""))
        if verdict != "manual" and level["level"] == art.RUNNING_LEVEL \
                and not level["not_verified"]:
            if cid in waived:
                view.not_checked(f"{who}: {art.NOT_RUNNING}: the report says the running "
                                 "app was used for it, and the evidence of that run was "
                                 "missing or changed; published without it at your "
                                 "decision")
                continue
            running += 1
        if verdict != "manual" and level["not_verified"]:
            view.not_checked(f"{who}: {art.NOT_RUNNING} (checked at: "
                             f"{level['level'] or 'not stated'}): {level['reason']}")
        if verdict == "met":
            tiers[tier] = tiers.get(tier, 0) + 1
            if tier == "Adequate":
                named.append(f"{who} Adequate: {row.get('Evidence', '')}")
        else:
            named.append(f"{who} {verdict}: {row.get('Evidence', '')}")
    # An Unjustified test change still open (the review's finding for it left
    # for want of a round, or signed off): the user decides, never a dead end.
    for f in ev["integrity"]:
        if f.get("Judgment", "").strip().lower() == "unjustified":
            view.decide(f"Test change not justified, still open: {f.get('Location', '')} "
                        f"{f.get('Finding', '')} ({gate_view.short(f.get('Reason', ''), 200)})"
                        " — ship it anyway?")
    justified = [f"{f.get('Location', '')} {f.get('Finding', '')} ({f.get('Reason', '')})"
                 for f in ev["integrity"]
                 if f.get("Judgment", "").strip().lower() == "justified"]
    tier_text = ", ".join(f"{v} {k}" for k, v in tiers.items())
    view.checks.append(
        f"Acceptance — {verdicts.get('met', 0)} met ({tier_text}) · "
        f"{verdicts.get('partial', 0)} partial · {verdicts.get('unmet', 0)} unmet · "
        f"{verdicts.get('manual', 0)} manual"
        + (f" · {running} checked against the running system (the built app was used "
           "through its own interface)" if running else ""))
    view.checks += [f"  {n}" for n in named]
    view.checks.append(f"  {ev['mutation_line'] or 'Mutation: not recorded'}")
    from . import app_run
    left = app_run.left_running(ad)
    if left:
        view.decide(left)
    if justified:
        view.checks.append(f"  Test changes: {len(justified)} justified — "
                           + "; ".join(justified))
    if ev["unresolved"] and not ev["unresolved"].lower().startswith("none"):
        view.decide("What the coder's evidence left unresolved: "
                    + gate_view.short(ev["unresolved"], 600))
    for change in ev["behavior_changes"]:
        view.decide("Behavior change no condition asked for (the old code behaved "
                    f"otherwise): {gate_view.short(change, 300)} — is it intended?")
    return view.lines() if own else None


def review_block(ad, view=None, names=None, triage=True, state=None):
    """The code and security reviews for a gate: their confidence and counts
    under Checks; each must-fix finding still open, a Low confidence and each
    pre-existing security finding for the user as a D item, named with its
    title; and one triage question per pre-existing finding (not with
    `triage` off: the main gate, where they were answered, and where each is
    listed under Checks with that answer). A must-fix finding the user signed
    off at a stop is listed under Checks, not asked again. Returns (the
    view's lines, questions) when no view is given, else ([], questions)."""
    own = view is None
    view = view or gate_view.View()
    if names is None:
        view.known.update(gate_view.finding_names(ad))
    questions = []
    for name in ("CODE_REVIEW.md", "SECURITY_REVIEW.md"):
        text = art.read(ad / name)
        head = art.header_line(text, "**Overall confidence")
        counts = art.header_line(text, "Must-fix:")
        label = name.split("_")[0].title()
        view.checks.append(f"{label} review — "
                           f"{head.replace('**', '').replace('Overall ', '')}")
        view.checks.append(f"  {counts}")
        if head and "Low" in head.split("—")[0]:
            view.decide(f"{label} review has Low confidence, which is not a clean pass: "
                        "say what failed before you accept it")
        signed = signed_off(state)
        for row in open_must_fix(text):
            item = (f"Open must-fix finding {row['ID']} at "
                    f"{row.get('Location', '').strip('`')} ({label.lower()} review)")
            if row["ID"] in signed:
                view.checks.append(f"  {item}: you signed it off at a stop; it ships "
                                   "listed in the PR description")
            else:
                view.decide(f"{item}: it ships listed in the PR description unless it "
                            "is fixed")
    for row in pre_existing_code(art.read(ad / "CODE_REVIEW.md")):
        view.checks.append(f"  Pre-existing code finding at "
                           f"{row.get('Location', '').strip('`')}: {row.get('Finding', '')}"
                           " (on code this change didn't touch: it never blocks; fix it in "
                           "a separate PR if you want it fixed)")
    pre = for_the_user(art.read(ad / "SECURITY_REVIEW.md"))
    if not triage:
        marks = (state or {}).get("marks") or {}
        for row in pre:
            answer = (marks.get(f"triage-{row['ID']}") or marks.get("triage-Others")
                      or {}).get("value") or "not answered"
            said = {"separate": "a separate PR", "ignore": "ignored"}.get(answer, answer)
            view.checks.append(f"  Pre-existing security finding {row['ID']} at "
                               f"{row.get('Location', '')}: {said} (your answer at the "
                               "ready-for-review gate)")
        pre = []
    for row in pre:
        view.decide(f"Pre-existing security finding {row['ID']} "
                    f"({row.get('Confidence', '')}) at {row.get('Location', '')}: "
                    "a separate PR, or ignore it? (asked below)")
    shown = pre if len(pre) <= 3 else pre[:2]
    for row in shown:
        questions.append(question(row["ID"], f"Pre-existing security finding "
                                  f"#{row['ID']}: {row.get('Finding', '')}", TRIAGE))
    if len(pre) > 3:
        rest = ", ".join(f"#{r['ID']} \"{gate_view.short(r.get('Finding', ''), 60)}\""
                         for r in pre[2:])
        questions.append(question("Others", f"The other pre-existing findings "
                                  f"({rest})", TRIAGE))
    return (view.lines(), questions) if own else ([], questions)


def signed_off(state):
    """The finding codes the user signed off at a stop: those its report named
    or their words did."""
    out = set()
    for o in (state or {}).get("overrides") or []:
        if o.get("choice") == "signoff":
            stop = o.get("stop") or {}
            out |= gate_view.shown(list(stop.get("report") or []) + [o.get("text") or ""])
    return {c for c in out if re.fullmatch(r"[CS]\d+", c)}


def open_must_fix(text):
    """A review report's must-fix rows whose Status is open (the code review's
    `## Must-fix` table, the security review's must-fix verdicts)."""
    rows = []
    for header, table in art.tables(text):
        if not {"ID", "Finding", "Status"} <= set(header):
            continue
        for row in table:
            verdict = art.cell_word(row.get("Verdict", "must-fix"))
            if art.is_open(row.get("Status", "")) and verdict == "must-fix":
                rows.append(row)
    return rows


def pre_existing_code(text):
    """CODE_REVIEW.md's `## Pre-existing` rows: findings on code the change
    didn't touch, listed for the user and never must-fix ([] in a report
    written before 6.0, which had no such section)."""
    body = art.find_section(text, "Pre-existing") or ""
    for header, rows in art.tables(body):
        if "Finding" in header:
            return [r for r in rows if r.get("Finding", "").strip()]
    return []


SEVERITY = {"high": 0, "medium": 1, "low": 2}


def for_the_user(sec):
    """SECURITY_REVIEW.md's pre-existing findings whose Verdict is `for the user`,
    most severe (by Confidence) first, in table order within a level."""
    body = art.find_section(sec, "Findings") or ""
    tables = [rows for header, rows in art.tables(body) if "Origin" in header]
    if not tables:
        return []  # no findings table: nothing was found
    _, rows = art.first_table(body, ("ID", "Origin", "Confidence", "Verdict"),
                              "SECURITY_REVIEW.md (Findings)")
    pre = [r for r in rows if r.get("Origin", "").strip().lower() == "pre-existing"
           and r.get("Verdict", "").strip().lower() == "for the user"]
    return sorted(pre, key=lambda r: SEVERITY.get(r.get("Confidence", "").strip().lower(),
                                                   len(SEVERITY)))


def fresh_or_fail(wt, ad, stale_message, *extra):
    """Run check-fresh.py: exit 1 is a STALE refusal, exit 2 could not run."""
    code, detail = check_fresh(wt, str(ad), *extra)
    if code != 0:
        raise Fail(f"{stale_message}\n{detail}", FAILED, "STALE")


def submodule_edits(wt):
    """`<submodule path>: <status line>` for each uncommitted edit in a submodule."""
    # No pipe: a `git status` failing inside a submodule fails the foreach.
    code, out, err = run(["git", "submodule", "foreach", "git status --porcelain"],
                         cwd=wt, check=False)
    if code != 0:
        raise Fail(f"git submodule foreach failed, so the submodules are unchecked: "
                   f"{(err or out).strip()}", CANNOT_RUN, "ERROR")
    edits, sub = [], "?"
    for line in out.splitlines():
        header = re.match(r"^Entering '(.*)'$", line)
        if header:
            sub = header.group(1)
        elif line.strip():
            edits.append(f"{sub}: {line}")
    return edits


def open_pr_summary(state, ad, args):
    """The opt-in gate before the first push: the checked build, no review yet."""
    view = pr_summary(state, ad, args, reviewed=False)
    view.notes.append("Not reviewed yet: the review runs on "
                      "the draft PR, alongside CI, once it is open")
    return view.lines(after_build=False), [], view.codes()


def ready_summary(state, ad, args):
    """The ready-for-review gate: the reviews on the draft, its CI, and the PR."""
    view = pr_summary(state, ad, args)
    p6 = state.get("phase6", {})
    pr = p6.get("pr")
    view.header.insert(0, f"Draft PR {p6.get('pr_url') or ('#' + str(pr))}, CI on the "
                          f"draft: {ci_text(state)}")
    asked = (state.get("gates") or [])
    last = next((g for g in reversed(asked) if g.get("gate") == "ready"), None)
    fix = overrides.gate_fix_result(state) if last and last["choice"] == "fix" else None
    if fix is not None:
        outcome = {"proposed": "needs your consent for a change to PLAN.md, an acceptance "
                               "check, a dependency or CI, and proposes it",
                   "cannot": "could not do it as you said it",
                   "failed": "did not finish"}[fix["status"]]
        view.decide(f"{UNMADE_FIX} (\"{gate_view.short(fix['text'])}\") was "
                    f"not made: the fixer {outcome}; nothing it changed stays"
                    + (f" (its report: {fix['report']})" if fix.get("report") else "")
                    + ". Answer again: fix it another way, go on without it, or, to "
                    "accept what it proposes, answer Fix these first with \"do what the "
                    "fixer's report proposes\"")
    if p6.get("exhausted"):
        open_ = "; ".join(str(x) for x in p6["exhausted"].get("open") or [] if x)
        view.decide("No round was left to correct what is still open"
                    + (f" ({open_})" if open_ else "")
                    + ": marking the PR ready ships it, listed in its description")
    recheck = state.get("risk_recheck") or {}
    if recheck.get("high"):
        view.decide("Risk: high after the build (" + "; ".join(recheck.get("why") or [])
                    + "): the reviewer checked it at effort "
                    + str(review_effort_of(state)) + ", sensitive paths weighted hardest"
                    + " when the change touches them")
    left = appeared.current(ad, state["worktree"], write=False)
    if left:
        view.decide(f"Left in the worktree by the running app ({len(left)}, not part of "
                    f"the change, not committed): {', '.join(left)}. A commit is refused "
                    "while they are there: delete them, or list them in the "
                    "repository's local exclude file, and fix the run recipe")
    if p6.get("pr_url"):
        view.details.insert(0, f"the PR description, written for people: {p6['pr_url']}")
    return view.lines(), view.questions, view.codes()


# How the ready gate's decision on a fix the fixer didn't make starts.
UNMADE_FIX = "The fix you asked for here"


def review_effort_of(state):
    """The effort the latest review pass ran its reviewer at."""
    passes = (state.get("phase6") or {}).get("passes") or []
    return (passes[-1].get("effort") if passes else None) or "not recorded"


def pr_summary(state, ad, args, reviewed=True):
    """The view the open-the-PR and ready-for-review gates share."""
    wt = state["worktree"]
    fresh_or_fail(wt, ad, "results are stale; re-run them first, never ask this gate "
                  "on them:", *(() if reviewed else ("--phase", "5")))
    missing, gate_entries, green = [], [], True
    base_signed = overrides.base_same(state)
    for check in state["settings"].get("gate", []):
        name = check.get("report", "")
        found = art.lint_report(ad / "lint" / name)
        if found["status"] not in ("pass", "skipped"):
            missing.append(name)
            gate_entries.append(f"{name} failing, {overrides.base_label(state)} by the user"
                                if name in base_signed else
                                f"{name} failing, signed off by the user")
            green = False
        elif found["status"] == "skipped":
            gate_entries.append(f"{name} skipped (CI runs it)")
        elif found["scope"].startswith(art.SCOPED_PREFIX):
            gate_entries.append(f"{name} pass (the change's tests; CI runs the whole check)")
        else:
            gate_entries.append(f"{name} pass")
    if missing and not set(missing) <= overrides.signed_reports(state) | base_signed:
        raise Fail(f"quality gate not green ({', '.join(missing)} missing or failing): "
                   "that is Phase 5's stop-and-report, not this gate", FAILED,
                   "PRECONDITION")
    subs = submodule_edits(wt)
    if subs:
        raise Fail("a submodule holds uncommitted edits, which this PR will not carry. "
                   "If any is source, stop and report: the pipeline never commits inside "
                   "a submodule. If all are generated output this run made, delete them "
                   "and run the gate summary again:\n" + "\n".join(subs), FAILED,
                   "PRECONDITION")
    files = change_files(state, ad)
    view = gate_view.View()
    known = view.known = gate_view.names(ad, state)
    view.hint = gate_view.first_gate(state)
    if not reviewed:  # the open-the-PR gate: the first the user sees after the plan
        view.header.append(f"Task: {state['task'].get('text', '')}")
    view.header.append(f"Branch {state['branch']} → {state['repo']['base']}")
    view.checks.append(f"Files changed: {len(files)}" + (
        f" ({', '.join(files[:8])}{', …' if len(files) > 8 else ''})" if files else ""))
    view.checks.append("Quality gate: " + ("green — " if green else "")
                       + ", ".join(gate_entries))
    # The contract is the user's: each change made to it since the seal comes
    # before everything else, for the user to accept or reverse; then each
    # question on it the run carried here instead of stopping (lib/questions.py):
    # the planner's reading of a condition that reads two ways, the reviewer's
    # spec problems. The open-the-PR gate, before any review, only names them.
    for item in contract_items(state, ad):
        view.decide(contract.gate_line(item))
    asked = question_items(state, ad)
    for q in asked:
        if q["status"] != "open":
            view.checks.append("Settled: " + cq.settled_line(q))
        elif reviewed:
            view.decide(cq.gate_line(q))
    waiting = [q for q in asked if q["status"] == "open"]
    if waiting and not reviewed:
        view.checks.append(f"Questions on the contract for the ready-for-review gate "
                           f"({len(waiting)}): " + "; ".join(cq.what(q) for q in waiting))
    for item in deviation_lines(state, ad, items=True):
        view.decide(f"The coder built it differently from the plan you approved: {item}")
    # What a fixer changed that the user's words did not ask for (the repo's
    # tooling, another module), and CI or a dependency it changed at their
    # words: theirs to accept or have put back. One put back since is gone.
    for _, line in overrides.beyond_items(state, live=set(files)):
        view.decide(line)
    if reviewed:
        acceptance_block(ad, state, view, known)
        _, view.questions = review_block(ad, view, known, state=state)
    if state["budget"]["remaining"] <= 0:
        view.notes.append("Budget exhausted: no round is left for a fix; an open must-fix "
                          "finding ships listed in the PR body")
    view.checks += overrides.summary_lines(state)
    return view


def change_files(state, ad):
    """The branch's whole change: the tests commits, any build commit, and the
    working tree on top (untracked files too), less the run's own files and
    what the running app left."""
    wt = state["worktree"]
    from .cmd_work import cut_commit
    cut = cut_commit(wt, state["repo"]["base"])
    names = git(wt, "diff", "--name-only", "--no-renames", cut).splitlines()
    names += git(wt, "ls-files", "--others", "--exclude-standard").splitlines()
    left = set(appeared.current(ad, wt, write=False))  # not part of the change
    return sorted({f for f in names if f and not f.startswith(".auto-dev/")
                   and f not in left})


def contract_items(state, ad):
    """The contract's changes with their reasons (lib/contract.py); a gate is
    never asked on a comparison that can't be read (exit 2)."""
    try:
        return contract.with_reasons(state, ad)
    except contract.ContractError as exc:
        raise Fail(f"cannot compare the contract with the sealed copy: {exc}",
                   CANNOT_RUN, "ERROR") from None


def question_items(state, ad):
    """The questions on the contract (lib/questions.py); a gate is never
    asked on a PLAN.md that can't be read (exit 2)."""
    try:
        return cq.items(state, ad)
    except contract.ContractError as exc:
        raise Fail(f"cannot read the questions on the contract: {exc}",
                   CANNOT_RUN, "ERROR") from None


def deviation_lines(state, ad, items=False):
    """Each deviation from the plan a coder recorded, by result, for the gate
    summaries: the coder built a step the way that works and said why. With
    `items`, one string per deviation, saying which file records it."""
    out, flat = [], []
    for e in state.get("log") or []:
        if e["worker"] != "coder" or e.get("status") != "ok" or e.get("aside"):
            continue
        path = Path(ad) / "deviations" / f"coder-{e['n']}.md"
        found = [ln.strip() for ln in _text(path).splitlines()
                 if re.match(r"\s*[-*]\s+\S", ln) and not contract.is_line(ln)]
        if found:
            out.append(f"Coder #{e['n']} deviated from the plan ({path}):")
            out += [f"  {item}" for item in found]
            flat += [f"{item.lstrip('-* ').strip()} (coder #{e['n']}, {path})"
                     for item in found]
    return flat if items else out


def _text(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def pr_number(state, args):
    pr = args.pr or state.get("phase6", {}).get("pr")
    if not pr:
        raise Fail("no PR number: pass --pr", CANNOT_RUN, "ERROR")
    return str(pr)


def ci_text(state):
    """The PR's CI result as a gate shows it: a result never watched to the end
    is never shown as if it might be green."""
    if state["settings"].get("ci") == "none":
        return "none"
    ci = state.get("phase6", {}).get("ci", {}).get("status", "not watched")
    if ci in ("unavailable", "timeout"):
        return f"not monitored ({ci}) — never assume green"
    if ci == "conflict":
        base = (state.get("repo") or {}).get("base") or "branch"
        return (f"not run — the PR conflicts with its base {base}, so GitHub ran no "
                "pull_request checks, and the run could not merge the base in itself "
                "(uncommitted changes in the worktree: commit or remove them and say "
                "`auto-dev continue`, which merges it; or the branch holds the base "
                "already: check the PR on GitHub) — never assume green")
    return ci


def main_summary(state, ad, args):
    """The main-merge gate: what changed since the PR was marked ready (people's
    reviews and comments, the merge state); the reviews and deviations the user
    saw at the ready-for-review gate are named again only when still open."""
    pr = pr_number(state, args)
    wt = state["worktree"]
    code, out, err = run(["gh", "pr", "view", pr, "--json",
                          ("url,isDraft,reviewDecision,reviews,comments,mergeable,"
                           "mergeStateStatus,headRefOid,state")], cwd=wt, check=False)
    if code != 0:
        raise Fail(f"gh pr view failed: {(err or out).strip()}", CANNOT_RUN, "ERROR")
    info = json.loads(out)
    if info.get("state") in ("MERGED", "CLOSED"):
        raise Fail(f"PR #{pr} is already {info['state']}: report it and stop", FAILED,
                   "PRECONDITION")
    if info.get("isDraft"):
        raise Fail(f"PR #{pr} is still a draft: mark it ready (`gh pr ready {pr}`) and "
                   "confirm its checks ran first", FAILED, "PRECONDITION")
    head = info.get("headRefOid", "")
    fresh_or_fail(wt, ad, f"the PR's head {head[:12]} holds code no result checked: "
                  "bring it in and re-run the stale results first.", "--ref", head)
    from .cmd_pr import MARKER  # the pipeline's own posts are not people's
    view = gate_view.View()
    known = view.known = gate_view.names(ad, state)
    people = [x for x in (info.get("comments") or []) + (info.get("reviews") or [])
              if MARKER not in (x.get("body") or "")]
    decision = info.get("reviewDecision") or "none"
    view.hint = gate_view.first_gate(state)
    view.header.append(f"PR {info.get('url', '#' + pr)}, CI: {ci_text(state)}")
    # A contract change the ready-for-review gate never showed (made since,
    # say from a PR comment) is the user's to decide here, first.
    seen = state.get("contract_seen") or {}
    changes = contract_items(state, ad)
    for item in changes:
        if seen.get(item["key"]) != item["digest"]:
            view.decide("Made since the ready-for-review gate: " + contract.gate_line(item))
    # A question on the contract raised since the ready-for-review gate (a
    # review pass on a correction for PR comments): the user's to decide here.
    asked = question_items(state, ad)
    for q in asked:
        if q["status"] == "open":
            view.decide(cq.main_line(q))
    if people:
        view.decide(f"People on the PR: review decision {decision}; {len(people)} human "
                    "review(s)/comment(s) — read them before you merge")
    elif decision not in ("none", "APPROVED"):
        view.decide(f"GitHub's review decision is {decision}, and nobody has reviewed or "
                    "commented yet: the merge may be refused until someone does")
    comment_lines(state, view)
    review_block(ad, view, known, triage=False, state=state)
    view.checks.append(f"Review decision: {decision}; {len(people)} human "
                       "review(s)/comment(s)")
    view.checks.append(f"Mergeable: {info.get('mergeable')} / "
                       f"{info.get('mergeStateStatus')}")
    view.checks.append(f"Head {head}: every result was checked on it; the merge is "
                       "locked to it")
    for item in changes:
        if seen.get(item["key"]) == item["digest"]:
            view.checks.append("Contract change, seen at the ready-for-review gate: "
                               + contract.describe(item) + contract.because(item))
    for q in asked:
        if q["status"] != "open":
            view.checks.append("Question on the contract: " + cq.settled_line(q))
    for item in deviation_lines(state, ad, items=True):
        view.checks.append(f"Built differently from the plan (you saw it at the "
                           f"ready-for-review gate): {item}")
    shown = {tuple(key) for key in state.get("beyond_seen") or []}
    for key, line in overrides.beyond_items(state, live=set(change_files(state, ad))):
        if tuple(key) in shown:
            view.checks.append(f"{line} (you saw it at the ready-for-review gate)")
        else:
            view.decide(f"Made since the ready-for-review gate: {line}")
    view.checks += overrides.summary_lines(state)
    view.details.append(f"the PR description: {info.get('url', '#' + pr)}")
    return view.lines(after_build=False), [], view.codes()


def comment_lines(state, view):
    """The main gate's lines on people's comments (cmd_next.comments_step):
    those the run did not act on, as the latest read found them, and replies
    of the coder's that could not be posted."""
    rounds = (state.get("phase6") or {}).get("comments") or []
    if not rounds:
        return
    last = rounds[-1]
    others = last.get("others") or []
    if others:
        authors = sorted({o.get("author") or "unknown" for o in others})
        view.decide(f"{len(others)} comment(s) on the PR the run did not act on: only "
                    "comments from people with write access to the repository go to "
                    f"the coder (from: {', '.join(authors)}). Read them on the PR "
                    f"({last.get('others_file')})")
    unposted = [f"{cid} ({why})" for r in rounds
                for cid, why in (r.get("replies") or {}).items()
                if str(why).startswith("not posted")]
    if unposted:
        view.decide(f"{len(unposted)} of the coder's replies to comments could not be "
                    "posted on the PR: " + "; ".join(unposted[:5])
                    + ("; …" if len(unposted) > 5 else "")
                    + ". Its replies files are under comments/")
    approvals = sorted({a.get("author") or "unknown" for r in rounds
                        for a in r.get("approvals") or []})
    if approvals:
        view.checks.append(f"Approved on the PR by: {', '.join(approvals)} (an approval's "
                           "words go to no one)")
    acted = sum(len(r.get("actionable") or []) for r in rounds)
    posted = sum(1 for r in rounds for why in (r.get("replies") or {}).values()
                 if why == "posted")
    view.checks.append(f"PR comments: {acted} from people with write access acted on by "
                       f"the coder, {posted} reply(ies) posted")


# ---------------------------------------------------------------- review-build

# The reviewer's scope, as CODE_REVIEW.md says it, from its brief's scope name.
SCOPES = {
    "first": "the whole change, as committed on the branch: {files}",
    "after-commit": "the uncommitted correction (the working tree against HEAD)",
    "outside": ("the commits pushed to the PR branch outside the pipeline "
                "(`git diff {since}`): {files}"),
}


@wrap
def review_build(args):
    from . import judgment
    ad = Path(args.dir)
    state = st.load(ad)
    n = args.pass_n or (state.get("phase6") or {}).get("review_pass") or 1
    folder = ad / "review" / f"pass-{n}"
    brief = next((b for b in reversed(state.get("briefs") or [])
                  if b.get("worker") == "reviewer"), None)
    if brief is None:
        raise Fail("no reviewer brief in state.json", CANNOT_RUN, "ERROR")
    sets = brief.get("sets") or {}
    judgment_md = art.read(folder / "JUDGMENT.md")
    report = ad / "CODE_REVIEW.md"
    earlier = judgment.snapshot_before(ad, n)
    if earlier is None:
        raise Fail(f"CODE_REVIEW.md already holds pass {n} or later and no snapshot of it "
                   f"before pass {n} was taken ({folder / 'CODE_REVIEW.before.md'}), so "
                   "the earlier passes' rows can't be carried: tell the user",
                   CANNOT_RUN, "ERROR")
    reviewed = str(sets.get("tree") or "").strip()
    tree = reviewed if reviewed and print_tree(state["worktree"]) == reviewed \
        else "changed during the run"
    scope = sets.get("scope") or ""
    scope = SCOPES.get(scope, scope).format(files=sets.get("files") or "none",
                                            since=sets.get("since") or "HEAD")
    try:
        text, result = judgment.build(
            branch=state.get("branch", ""), pass_n=n, scope=scope,
            tree=tree, judgment_md=judgment_md, earlier_md=earlier)
    except judgment.JudgmentError as exc:
        emit(args.json, "MALFORMED", f"{folder / 'JUDGMENT.md'} can't be used; fix it and "
             "run review-build again", problem=str(exc).splitlines())
        return FAILED
    coder = list(result["open_ids"])
    corrections = folder / "corrections.md"
    staged = folder / ".corrections.md.build"  # both written whole, or neither
    tmp = report.with_name(".CODE_REVIEW.md.build")
    try:
        staged.write_text("# Required changes\n" + ("" if coder else "None.\n"),
                          encoding="utf-8")
        add_corrections(text, staged, coder)
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(report)
        staged.replace(corrections)
    finally:
        staged.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    emit(args.json, "BUILT", f"{report} and {corrections}", next=result["next"],
         must_fix_open=result["must_fix_open"])
    return 0
