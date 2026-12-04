"""autodev.py commit / ci-watch / merge-pr / cleanup-worktree.

Phase 6's git and gh steps. Each takes `--dir <artifact-dir>` (default
`./.auto-dev`) and `--json`, re-reads git and gh rather than trusting the stored
state, and records what it did in state.json.

commit --message "<subject>" [--body TEXT]
    The subject is written as the repo writes one (profile.md's Commit
    format line; references/ship.md, section 3).
    Re-checks that every report checked the code as it is now (check-fresh.py;
    before the first review pass, which runs on the draft PR, only the quality
    gate's lint reports),
    refuses when a line of the committed acceptance checks changed before
    the contract is sealed (after the seal, a change to a check is shown and
    judged, never refused here: lib/contract.py), stages every
    changed path outside .auto-dev/ by name (deleted paths with
    `git rm --cached`), runs check-staged.py on exactly that list, commits, then
    checks the commit carries the checked code (check-fresh.py --ref HEAD) and
    records it as the verified commit. Unstages everything it staged if any
    step before the commit fails. The commit is recorded before it is checked:
    if that check cannot run (exit 2, which names the commit), run `commit`
    again on the clean tree and it checks that commit instead of committing.
    `next` uses the same path for commits pushed to the PR branch outside the
    pipeline, once they are brought into the worktree and re-checked.
    While the base merge `next` made is in progress (the PR conflicted with
    its base; MERGE_HEAD is set), the commit is that merge, with both
    parents; it refuses while a file the merge conflicted in still holds a
    conflict marker.
    Refuses first, before anything is staged, while a file the running app
    left in the worktree is still there (`app down` lists it under
    appeared: and records it in <artifact-dir>/app-appeared.json): it names
    each one; delete it, or list it in the repository's local exclude file
    (unstaging it first when it is in the index), and fix the run recipe.
    Exit: 0 committed and verified (push it); 1 refused: stale results (run
    `next`: it re-runs them), nothing to commit, an unsealed acceptance check
    changed, a conflict marker left in a base merge, a base merge no longer
    in progress that the commit would carry with one parent
    (BASE-MERGE-LOST), staged-set check or the commit failed; 2 could not run, as below, or a
    file the running app left is there (`next` stops and asks the user
    before it would ask for a commit); 3 committed but NOT verified: do
    not push, stop and report.
    A refusal is recorded for `next` as `commit_attempt`, except "nothing to
    commit" (`next` never asks for a commit with nothing changed: when a
    correction was committed by hand and HEAD already holds the code every
    result checked, `next` records HEAD as the verified commit itself) and
    exit 2.

ci-watch [--pr N] [--sha COMMIT] [--max-wait SECONDS] [--interval SECONDS]
         [--grace SECONDS]
    Polls the PR's checks with `gh pr checks` (GitHub Actions, and CircleCI or
    other CI that reports to GitHub). Watches --sha (any id git resolves to a
    commit in the worktree; the full id is recorded), or the local HEAD without
    it: `next` names the pushed commit, so a tests commit made on top of it
    and not yet pushed doesn't hide its checks. Gives up after --max-wait
    (default 540; the Bash tool moves a call still running after 180 s to the
    background and tells the orchestrator when it ends) and reports PENDING;
    the overall bound is the profile's CI timeout, counted from the first watch of this
    commit (a watch after a final result — green, red, timeout, unavailable,
    conflict —
    starts the clock again). Checks count only once the PR's head on GitHub is
    the watched commit; until then the watch is pending. "No checks reported", or a PR head
    that is still another commit, is pending for --grace seconds (default 300),
    then the watcher is unavailable. No check on the watched commit while GitHub
    says the PR conflicts with its base is CONFLICT at once: GitHub runs no
    pull_request workflow on a conflicting PR. Once the PR is marked ready (`mark
    pr-ready`), green counts only when a check started after the mark, or
    --grace seconds after it: workflows that skip drafts take a moment to
    register, and until then the draft's old checks still read green.
    CI provider `none` skips the watch.
    Exit: 0 green, or skipped (CI: none); 1 red: the failing checks are printed
    with their links; 3 pending (PENDING: `next` watches again) or timed out
    (TIMEOUT: CI still running at the profile's CI timeout); 4 the watcher is
    unavailable (no checks after the grace period, or a provider gh cannot
    see), or the PR conflicts with its base and no check reported (CONFLICT:
    `next` merges the base into the branch itself, a merge and never a
    rebase, and re-checks the merge before it is pushed); 2 could not run, as
    below, or --sha names no
    commit. Whatever it exits, run `next`: it asks for `ci-watch` again only
    while CI is PENDING, after TIMEOUT or UNAVAILABLE the gates show CI as not
    monitored, and after CONFLICT it merges the base in (when it can't, the
    gates show CI as not run). Never assume green.

merge-pr --pr N --sha <checked commit>
    `gh pr merge` with the repo's allowed method (squash first), locked with
    --match-head-commit, never --admin; then confirms the PR state is MERGED.
    A squash or merge commit's body is the description's section the summary
    was written in (`## Summary`, or the PR template's own, such as
    `## Description`, as generate recorded it; read with `gh pr view N --json
    body`), up to the next `## ` heading, trimmed, without any line holding a
    claude.ai session link: never the whole description. With no such section
    the body is empty (the subject is the PR title either way). A rebase merge passes no body.
    Exit: 0 merged; 1 the head moved (re-check the code and ask the main gate
    again); 2 could not run: gh missing, signed out, offline or too old, the
    repo's merge methods or the PR's description unreadable (nothing merged),
    or the merge succeeded but the PR's state
    could not be read (it says so, and records the merge as `unknown`, so
    `next` never offers it again); 3 queued or auto-merge
    enabled, not merged (report and stop; don't move Jira); 4 refused (report
    the requirement blocking it and stop).

cleanup-worktree
    Removes the run's worktree from the main checkout with `git worktree
    remove` (never --force). Only after the final report: it deletes
    .auto-dev/ (and, on a run that held checks back, their folder outside
    the worktree). Refuses a worktree the user made (the run started in it).
    A removal git refuses is recorded as the worktree kept (the cleanup gate's
    `keep`), so the run is finished and `next` no longer gives this command.
    When git removed part of the worktree before it failed (it unregisters
    the tree all the same), the REFUSED says so and names what is left, which
    the user removes by hand. If the run's state.json is still there, it is
    recorded as kept in the same way and the REFUSED says .auto-dev/ is still
    there; if the state went with the tree, nothing is recorded.
    Exit: 0 removed; 1 git refused (files are listed; leave it), git removed
    part of the worktree (what is left is listed; the user removes it by
    hand), or the worktree is the user's own.

All of them exit 2 when they could not run (no state, git or gh missing, an
unexpected error) — never a pass.
"""

import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import appeared, base_merge, codes
from . import artifacts as art
from . import state as st
from .output import CANNOT_RUN, FAILED, Fail, emit
from .proc import git, run

SCRIPTS = Path(__file__).resolve().parent.parent
ARTIFACTS = ".auto-dev/"
TRAILER = "Co-Authored-By: Claude Code <noreply@anthropic.com>"
EXIT_NOT_VERIFIED = EXIT_PENDING = EXIT_QUEUED = 3
EXIT_UNAVAILABLE = EXIT_REFUSED = 4
BODY_LIMIT = 60000
# The headings the evidence block (cmd_pr.evidence) must hold. The rest of
# the description is the repo's form.
STRICT_HEADINGS = ("### Acceptance conditions", "#### Checks for a person",
                   "#### Changes to tests", "#### Test strength", "### Quality gate",
                   "### Review", "### Assumptions to check")
ATTRIBUTION = "Generated with [Claude Code](https://claude.com/claude-code)"
# The ID forms the run's artifacts use (lib/codes.py): condition (P1, PS1, and
# CS1 in a run started before 5.3), finding (C1, S1) and mutant (M1) numbers.
# Only the IDs this run's artifacts define are flagged, so "S3" or "M1" in
# ordinary prose passes unless the run has such an item.
ID_FORM = codes.pattern(("P", "PS", "CS", "C", "M", "S"))
ID_DEF_RE = re.compile(rf"^\s*\|\s*({ID_FORM})\s*\||^#+\s*({ID_FORM})\b|"
                       rf"^\s*({ID_FORM})\.\s", re.MULTILINE)
ID_SOURCES = ("PLAN.md", "acceptance/MANIFEST.md", "SPEC_EVAL.md", "CODE_REVIEW.md",
              "SECURITY_REVIEW.md")
ID_USE_RE = re.compile(rf"(?<![\w/.-])({ID_FORM})(?![\w-])")
# A region the PR description quotes word for word (cmd_pr.QUOTE_OPEN): its
# test names, commands and output, and the workers' words. `pr publish` cuts
# the output blocks only in a region generate() recorded (phase6.quoted holds
# each one's digest). The lint reads none of what generate() wrote
# (cmd_pr.by_hand), quoted or not.
QUOTED_RE = re.compile(r"<!-- auto-dev:quoted -->\n.*?^ *<!-- /auto-dev:quoted -->$",
                       re.MULTILINE | re.DOTALL)
# A marker of the description's own (cmd_pr: the evidence block's, a quoted
# region's, the closing `<!-- auto-dev -->`), which the orchestrator never writes.
MARKER_LINE_RE = re.compile(r"<!--\s*/?auto-dev\b")
# How the acceptance section of a draft opened with no evidence starts
# (cmd_pr.not_verified writes it).
NOT_VERIFIED_YET = "Not verified yet. The tests for these requirements"
# Terms only the pipeline uses; words like "verifier" are ordinary English.
TERMS_RE = re.compile(r"\b(held-out|fail-to-pass|pass-to-pass)\b", re.IGNORECASE)
# An evidence tier only where it reads as one: a table cell, bold, or next to
# "tier" or "evidence". "Strong passwords" is prose.
TIERS = r"(?:Strong|Adequate|Weak)"
TIER_RE = re.compile(rf"\|\s*{TIERS}\s*\||\*\*{TIERS}\*\*|"
                     rf"\b{TIERS}\s+(?i:tier|evidence)\b|"
                     rf"\b(?i:tier)\s*[:=(]?\s*{TIERS}\b")
# A secret's value: quoted, or 6+ non-space characters, except what reads as a
# type annotation: a common type name (`token: string`), or an identifier
# followed by `;` `,` `}` or `)` (`{ token: Token }`, `f(password: Secret)`).
TYPE_NAMES = (r"(?:string|number|boolean|bool|str|int|float|bytes|any|unknown|object|"
              r"null|undefined|none|optional|secretstr)")
SECRET_VALUE = (r"(?:[\"'][^\"'\s]{6,}[\"']|"
                r"(?!" + TYPE_NAMES + r"(?!\w))(?![A-Za-z_][\w.]*\s*[;,})])\S{6,})")
SECRET_RE = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*"
                       r"PRIVATE KEY|xox[baprs]-[A-Za-z0-9-]{10,}|"
                       r"(?:password|passwd|secret|token|api[_-]?key)\s*[=:]\s*"
                       + SECRET_VALUE + ")", re.IGNORECASE)
# What stands where a credential was, in the command and output a description
# quotes from the running application (redact). A line that holds only this
# for a value is no secret: clean() and the lint read it as a short word.
REDACTED = "<redacted>"
# Where a whole line, or a run of lines (a private key), was held back.
WITHHELD = "<redacted: withheld because it looked like a credential>"
REDACT_MAX = 4000  # characters of one line redact() reads: every pattern is bounded
# A name that holds a credential, as a flag, a field, a header, a variable or
# a query parameter. A strong word counts inside a longer name
# (AWS_SECRET_ACCESS_KEY, access_token, X-Amz-Signature) when no letter or
# digit follows it (`--tokenizer` and `total_tokens` are no secrets); a short
# one (key, sid, code) only as the whole name (`primary_key` is none).
_STRONG = (r"(?:pass(?:word|wd)|pwd|secret|token|api[_-]?key|signature|csrf|xsrf|"
           r"credentials?|private[_-]?key|access[_-]?key|session[_-]?id|jsessionid|"
           r"phpsessid)")
_SHORT = r"(?:key|code|sig|sid|auth|session)"
_NAME = (r"(?:[\w-]{0,60}?" + _STRONG + r"(?![A-Za-z0-9])[\w-]{0,60}|(?<![\w-])" + _SHORT
         + r"(?![\w-]))")
# A header whose whole value is the credential, spaces and all.
_HEADER = r"(?<![\w-])(?:(?:proxy-)?authorization|(?:set-)?cookie)(?![\w-])"
# An optional quote around a name or a value: single, double, or either with
# a backslash before it (JSON inside a quoted string).
_Q = r"""(?:\\?["'])?"""
_QUOTED = (r"""\\?"(?:[^"\\\n]|\\[^"\n]){0,2000}?\\?"|\\?'(?:[^'\\\n]|\\[^'\n]){0,2000}?\\?'"""
           r"""|\[[^\]\n]{0,2000}\]""")
_NOT_DONE = r"(?!" + re.escape(REDACTED) + r")"
_BARE = _NOT_DONE + r"(?!" + TYPE_NAMES + r"(?![\w.]))" + r"""[^\s'",;&}\])]{1,2000}"""
_TO_QUOTE = _NOT_DONE + r"""[^'"\r\n]{1,2000}"""
# Token shapes that are a credential wherever they stand.
_SHAPES = (
    r"\beyJ[A-Za-z0-9_-]{5,2000}\.[A-Za-z0-9_-]{5,2000}\.[A-Za-z0-9_-]{0,2000}",  # a JWT
    r"\bgh[pousr]_[A-Za-z0-9]{20,255}", r"\bgithub_pat_[A-Za-z0-9_]{20,255}",
    r"\bglpat-[A-Za-z0-9_-]{20,255}", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}",
    r"\bxox[baprs]-[A-Za-z0-9-]{10,255}", r"\bsk-[A-Za-z0-9_-]{20,255}",
    r"\b(?:sk|pk|rk)_(?:live|test)_[0-9A-Za-z]{16,255}", r"\bAIza[0-9A-Za-z_-]{35}",
    r"\bya29\.[0-9A-Za-z_-]{20,2000}", r"\bnpm_[A-Za-z0-9]{36}",
    r"\bSG\.[A-Za-z0-9_-]{16,255}\.[A-Za-z0-9_-]{16,255}", r"\bhf_[A-Za-z0-9]{30,255}",
    r"\bdop_v1_[a-f0-9]{64}", r"\bshp(?:at|ss|ca|pa)_[a-fA-F0-9]{32}",
    r"\bpypi-[A-Za-z0-9_-]{40,2000}")
_FLAGS = re.IGNORECASE
SHAPE_RE = re.compile("|".join(_SHAPES))
SCHEME_RE = re.compile(r"\b(bearer|basic)\s+" + _NOT_DONE + r"[A-Za-z0-9._~+/=-]{6,2000}",
                       _FLAGS)
USERINFO_RE = re.compile(r"""(\b[a-z][a-z0-9+.-]{0,20}://)[^/\s:@'"]{1,200}"""
                         r"""(?::[^/\s@'"]{0,200})?@""", _FLAGS)
HEADER_RE = re.compile(r"(?P<pre>" + _HEADER + _Q + r"\s{0,10}[:=]\s{0,10})(?P<v>" + _QUOTED
                       + "|" + _TO_QUOTE + ")", _FLAGS)
FIELD_RE = re.compile(r"(?P<pre>" + _NAME + _Q + r"\s{0,10}[:=]\s{0,10})(?P<v>" + _QUOTED
                      + "|" + _BARE + ")", _FLAGS)
# `--password pw`, `--password 'pw'`: a flag and its value as the next word.
FLAG_RE = re.compile(r"(?P<pre>(?<![\w-])--?(?:" + _NAME + r"|(?:cookie)(?![\w-]))[ \t]{1,10})"
                     r"(?P<v>" + _QUOTED + "|(?!-)" + _BARE + ")", _FLAGS)
# In a command only: the user flag's `name:password`, quoted or attached, and
# a cookie flag's `name=value` (a cookie file's name has no `=`).
USER_RE = re.compile(r"""(?P<pre>(?:^|(?<=\s))(?:--user[ =]{1,10}|-u ?))(?P<v>"""
                     + _QUOTED + r"""|[^\s'":-][^\s'":]{0,200}:[^\s'"]{1,2000})""")
COOKIE_FLAG_RE = re.compile(r"""(?P<pre>(?:^|(?<=\s))(?:--cookie[ =]{1,10}|-b ?))(?P<v>"""
                            + _QUOTED + r"""|[^\s'"=-][^\s'"=]{0,200}=[^\s'"]{1,2000})""")
KEY_BEGIN_RE = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY", re.IGNORECASE)
KEY_END_RE = re.compile(r"-----END [A-Z0-9 ]{0,40}PRIVATE KEY", re.IGNORECASE)


def _value(match, needs=""):
    """`match` with its value replaced by REDACTED, inside the quotes or
    brackets it had. `needs`: a character a quoted value must hold to count."""
    value = match.group("v")
    if value.startswith("["):
        return match.group("pre") + "[" + REDACTED + "]"
    opened = re.match(r"""\\?["']""", value)
    if not opened:
        return match.group("pre") + REDACTED
    quote = opened.group(0)
    inner = value[len(quote):len(value) - len(quote)]
    if inner == REDACTED or (needs and needs not in inner):
        return match.group(0)
    return match.group("pre") + quote + REDACTED + quote


def redact(text, command=False):
    """One line of `text` with each credential's value replaced by REDACTED:
    an Authorization, Proxy-Authorization, Cookie or Set-Cookie header (also
    as a JSON key), `Bearer <value>`, the userinfo of a URL, a JWT and other
    token shapes, and the value of a name that holds a credential (password,
    secret, token, API key, signature, session id, csrf, credentials, private
    key; key, code, sig, sid, auth and session as a whole name), written as
    `name=value`, `name: value`, a JSON field or a flag, with or without
    quotes. With `command`, also a user flag's `name:password` and a cookie
    flag's `name=value`. The line stays, so a reader sees what was run and
    that a value was removed. A deny-list: it catches the forms it knows and
    is no guarantee. Only the first REDACT_MAX characters are read; a longer
    line is cut there, at the last space, with `…`."""
    if len(text) > REDACT_MAX:
        text = text[:REDACT_MAX].rsplit(None, 1)[0][:REDACT_MAX] + "…" \
            if " " in text[:REDACT_MAX] else "…"
    text = SHAPE_RE.sub(REDACTED, text)
    text = HEADER_RE.sub(_value, text)
    text = SCHEME_RE.sub(lambda m: f"{m.group(1)} {REDACTED}", text)
    text = USERINFO_RE.sub(lambda m: f"{m.group(1)}{REDACTED}@", text)
    text = FIELD_RE.sub(_value, text)
    text = FLAG_RE.sub(_value, text)
    if command:
        text = USER_RE.sub(_value, text)
        text = COOKIE_FLAG_RE.sub(lambda m: _value(m, "="), text)
    return text


def redact_lines(lines):
    """`lines` of output, each redacted; every line from a `BEGIN … PRIVATE
    KEY` line through its `END` line (or the last line, with no END) held
    back as one WITHHELD line; and a line SECRET_RE still matches after that
    replaced by WITHHELD, never dropped without a word."""
    out, inside = [], False
    for line in lines:
        if inside:
            inside = not KEY_END_RE.search(line)
            continue
        if KEY_BEGIN_RE.search(line):
            out.append(WITHHELD)
            inside = not KEY_END_RE.search(line)
            continue
        line = redact(line)
        out.append(WITHHELD if looks_secret(line) else line)
    return out


def looks_secret(text):
    """SECRET_RE's matches in `text`, a REDACTED value not counted as one."""
    return SECRET_RE.findall(text.replace(REDACTED, "x"))


CHECKED_RE = re.compile(r"Checked at commit\s+([0-9a-f]{7,64})")
# gh failing before GitHub answered: misused, signed out, or offline. Checked
# before HEAD_MOVED_RE, since gh's usage text names --match-head-commit.
GH_BROKEN_RE = re.compile(
    r"unknown (flag|command|shorthand flag)|^usage:|\bUsage:|accepts \d+ arg|"
    r"not logged in|gh auth login|authentication (failed|required)|bad credentials|"
    r"HTTP 401|could not resolve host|no such host|connection (refused|reset|timed out)|"
    r"network is unreachable|i/o timeout|TLS handshake timeout|dial tcp|"
    r"error connecting to|check your internet connection|githubstatus\.com|"
    r"HTTP 5\d\d|context deadline exceeded",
    re.IGNORECASE | re.MULTILINE)
HEAD_MOVED_RE = re.compile(r"head (branch )?(was modified|has moved)|not the expected head|"
                           r"expected head (sha|oid)", re.IGNORECASE)
# The squash commit's body: the description's Summary, up to the next `## `.
SESSION_LINK_RE = re.compile(r"claude\.ai/code/session", re.IGNORECASE)
# A stored CI status that ends a watch: watching the same commit again starts anew.
FINAL_CI = ("green", "red", "unavailable", "timeout", "conflict")
GH_MIN_WAIT, GH_MAX_WAIT = 10, 60  # seconds one gh call may take during a watch


def add_arguments(parser, name):
    parser.add_argument("--dir", default=".auto-dev", help="the run's .auto-dev/")
    if name == "commit":
        parser.add_argument("--message", required=True, help="the commit subject")
        parser.add_argument("--body", default="")
    elif name == "ci-watch":
        parser.add_argument("--pr", help="the PR number (default: from state)")
        parser.add_argument("--sha", help="the commit to watch (default: the local HEAD)")
        parser.add_argument("--max-wait", type=int, default=540)
        parser.add_argument("--interval", type=int, default=30)
        parser.add_argument("--grace", type=int, default=300)
    elif name == "merge-pr":
        parser.add_argument("--pr", required=True)
        parser.add_argument("--sha", required=True, help="the checked commit")


def load(args):
    try:
        return st.load(args.dir)
    except st.StateError as exc:
        raise Fail(str(exc), CANNOT_RUN, "ERROR") from None


def check_fresh(worktree, artifact_dir, *extra):
    code, out, err = run([sys.executable, str(SCRIPTS / "check-fresh.py"),
                          worktree, artifact_dir, *extra], check=False)
    if code == 2:
        raise Fail(f"check-fresh.py could not run: {err.strip()}", CANNOT_RUN, "ERROR")
    return code, (err or out).strip()


def changed_paths(worktree):
    """(paths to add, paths to remove from the index) outside .auto-dev/."""
    # surrogateescape: a file name that isn't UTF-8 is read without crashing and
    # passed back to git as the same bytes.
    out = git(worktree, "status", "--porcelain=v1", "-z", "--untracked-files=all",
              "--no-renames", "--ignore-submodules=dirty", errors="surrogateescape")
    add, remove = [], []
    for entry in out.split("\0"):
        if len(entry) < 4:
            continue
        code, path = entry[:2], entry[3:]
        if path.startswith(ARTIFACTS):
            continue
        if "D" in code and not Path(worktree, path).exists():
            remove.append(path)
        else:
            add.append(path)
    return add, remove


def unstage(worktree, paths):
    if paths:
        git(worktree, "reset", "-q", "--", *paths, check=False)


def commit(args):
    state = load(args)
    try:
        return make_commit(args, state)
    except Fail as exc:
        if exc.code != CANNOT_RUN and exc.token != "NOTHING":
            state.setdefault("phase6", {})["commit_attempt"] = {
                "result": exc.token.lower(), "seq": st.seq(state)}
            st.save(args.dir, state)
        raise


def app_left_files(ad, wt):
    """Refuse while a file the running app left in the worktree is there:
    `commit` stages every untracked path, so it would ship with the change."""
    left = appeared.current(ad, wt)
    if left:
        raise Fail(f"{len(left)} file(s) the running app left in the worktree are still "
                   f"there: {', '.join(left)}. `app down` listed them under appeared: and "
                   f"recorded them in {appeared.path(ad)}; they are not part of the change, "
                   f"and a commit would take them. {appeared.remedy(wt, left)}; then run "
                   "`commit` again. Nothing was staged",
                   CANNOT_RUN, "ERROR")


def make_commit(args, state):
    wt, ad = state["worktree"], state["artifact_dir"]
    app_left_files(ad, wt)
    add, remove = changed_paths(wt)
    phase6 = state.setdefault("phase6", {})
    unverified = phase6.get("unverified_commit")
    if not add and not remove and unverified \
            and git(wt, "rev-parse", "HEAD").strip() == unverified:
        # An earlier run committed but could not finish checking the commit.
        return verify_commit(args, state, unverified, 0)
    lost = phase6.get("base_merge") or {}
    if not base_merge.merge_head(wt) and lost.get("started") and not lost.get("committed") and \
            git(wt, "merge-base", "--is-ancestor", lost["base"], "HEAD",
                check=False)[0] != 0:
        raise Fail("the base merge a correction was resolving is no longer in progress "
                   "(no MERGE_HEAD), and a commit now would carry the base's changes with "
                   "one parent: run `next`, which says how to go on", FAILED,
                   "BASE-MERGE-LOST")
    # Before freshness: a changed check also makes the reports stale, and
    # re-running them would not undo it.
    broken = changed_checks(state)
    if broken:
        raise Fail("the committed acceptance checks changed in a run that predates the "
                   "contract's seal, where no gate can show the change: "
                   + ", ".join(broken), FAILED, "CHECKS-CHANGED")
    code, detail = check_fresh(wt, ad, *fresh_phase(state))
    if code != 0:
        raise Fail(f"results are stale; run `next`, which re-runs them:\n{detail}",
                   FAILED, "STALE")
    base_merge.recover(wt)
    merging = base_merge.merge_head(wt)
    if not add and not remove and not merging:
        # A merge in progress is committed even when its tree is HEAD's (every
        # conflict resolved to this branch's side): the base is in it then.
        raise Fail("nothing to commit", FAILED, "NOTHING")
    if merging:
        # The base merge `next` left in progress: committed with both parents,
        # never with a conflict marker left in a file it conflicted in.
        recorded = (phase6.get("base_merge") or {}).get("conflicts") or []
        left = base_merge.with_markers(wt, sorted(set(recorded) | set(base_merge.unmerged(wt))))
        if left:
            raise Fail("the base merge in progress still has conflict markers in: "
                       + ", ".join(left) + " (resolve them, then run `next`)", FAILED,
                       "CONFLICT-MARKERS")
    staged = add + remove
    try:
        if add:
            git(wt, "add", "--", *add)
        if remove:
            git(wt, "rm", "-q", "--cached", "--ignore-unmatch", "--", *remove)
        expect = staged
        if merging:
            # A conflict resolved to HEAD's side is staged with nothing to
            # record: only the paths that still differ from HEAD are expected.
            now = set(git(wt, "diff", "--cached", "--name-only", "--no-renames", "-z",
                          errors="surrogateescape").split("\0"))
            expect = [p for p in staged if p in now]
        expect = ["--expect", *expect] if expect else []
        code, out, err = run([sys.executable, str(SCRIPTS / "check-staged.py"), wt,
                              *expect], check=False)
        if code != 0:
            raise Fail(f"check-staged.py exited {code}:\n{(err or out).strip()}",
                       CANNOT_RUN if code == 2 else FAILED, "NOT-CLEAN")
        message = ["-m", args.message] + (["-m", args.body] if args.body else [])
        code, out, err = git(wt, "commit", "-q", *message, "-m", TRAILER, check=False)
        if code != 0:
            raise Fail(f"git commit failed: {(err or out).strip()}", FAILED, "COMMIT-FAILED")
    except BaseException:  # any failure before the commit leaves nothing staged
        unstage(wt, staged)
        raise
    sha = git(wt, "rev-parse", "HEAD").strip()
    # Record the commit before checking it, so a check that cannot run (or a
    # killed process) leaves state describing the commit; a re-run verifies it.
    phase6["unverified_commit"] = sha
    if merging and phase6.get("base_merge") and not phase6["base_merge"].get("committed"):
        phase6["base_merge"]["committed"] = sha
        st.add_note(state, f"committed the merge of {merging[:12]} from the base as {sha}")
    st.add_note(state, f"committed {sha}; checking it carries the checked code")
    st.save(args.dir, state)
    return verify_commit(args, state, sha, len(staged))


def changed_checks(state):
    """The committed acceptance checks' lines changed or removed in the
    worktree of a run whose checks were committed before the contract's seal
    existed (where no gate can show the change), as `path:line` (`path` for
    a file that is gone). Once sealed, a change to a check is never refused
    here: the gates, the PR description and the reviewer show and judge it
    (lib/contract.py). A seal that is missing where one was made is exit 2."""
    from . import contract, protected
    shas = [c["sha"] for c in state.get("tests_commits") or []]
    if not shas or state.get("contract"):
        return []
    if state.get("contract_stamp") or contract.seal_commit(state):
        raise Fail("state.json has lost its sealed copy of the contract (`contract`): "
                   "the changes to the checks can't be shown, so nothing is committed",
                   CANNOT_RUN, "ERROR")
    try:
        return protected.locations(state["worktree"], shas)
    except protected.GuardError as exc:
        raise Fail(f"cannot check the committed acceptance checks: {exc}",
                   CANNOT_RUN, "ERROR") from None


def fresh_phase(state):
    """The check-fresh arguments a commit is held to: Phase 5's reports for the
    first commit, which opens the draft PR before any review; every report once
    a review pass has run."""
    return () if state.get("phase6", {}).get("passes") else ("--phase", "5")


def record_verified(state, sha):
    """Record `sha`, checked to carry the checked code, as the verified commit
    (in `state`, not saved). `next` uses it too, for a commit made by hand
    that already holds that code (cmd_next.committed_by_hand)."""
    phase6 = state.setdefault("phase6", {})
    phase6.pop("unverified_commit", None)
    phase6["verified_sha"] = sha
    # Every commit the run verified: `next` tells the run's own pushed commit,
    # rewritten in the worktree since, from a head someone else pushed.
    verified = phase6.setdefault("verified_shas", [])
    if sha not in verified:
        verified.append(sha)
    phase6["commit_seq"] = st.seq(state)


def verify_commit(args, state, sha, paths):
    """Check the commit carries the checked code; record it as verified or not."""
    wt, ad = state["worktree"], state["artifact_dir"]
    phase6 = state.setdefault("phase6", {})
    code, out, err = run([sys.executable, str(SCRIPTS / "check-fresh.py"), wt, ad,
                          "--ref", sha, *fresh_phase(state)], check=False)
    detail = (err or out).strip()
    if code not in (0, 1):
        raise Fail(f"commit {sha} was made, but check-fresh.py could not check it "
                   f"(exit {code}): {detail}\nDo not push. Fix that, then run "
                   "`autodev.py commit` again: it checks this commit without "
                   "committing again.", CANNOT_RUN, "ERROR")
    if code != 0:
        phase6["commit_attempt"] = {"result": "not-verified", "seq": st.seq(state)}
        st.add_note(state, f"commit {sha} holds code no result checked; not pushed")
        st.save(args.dir, state)
        emit(args.json, "NOT-VERIFIED", f"commit {sha} holds code no result checked: "
             "do not push; stop and report", detail=detail)
        return EXIT_NOT_VERIFIED
    record_verified(state, sha)
    st.add_note(state, f"verified commit {sha}")
    st.save(args.dir, state)
    emit(args.json, "COMMITTED", sha, paths=paths,
         next="push with `git push -u origin HEAD` (never --force)")
    return 0


def gh_json(cwd, *args, timeout=None):
    code, out, err = run(["gh", *args], cwd=cwd, check=False, timeout=timeout)
    return code, out, err


def ci_watch(args):
    state = load(args)
    wt = state["worktree"]
    provider = state["settings"].get("ci", "none")
    if provider == "none":
        emit(args.json, "SKIPPED", "CI: none — no CI to watch; say so at the gate")
        return 0
    sha = watched_commit(wt, args.sha)
    if provider == "gitlab":
        state.setdefault("phase6", {})["ci"] = {
            "sha": sha, "status": "unavailable", "failing": [], "seq": st.seq(state)}
        st.save(args.dir, state)
        emit(args.json, "UNAVAILABLE", "ci-watch reads GitHub checks only; GitLab CI "
             "can't be watched here: run `next`; the main gate shows CI as not "
             "monitored — never assume green")
        return EXIT_UNAVAILABLE
    pr = args.pr or state.get("phase6", {}).get("pr")
    if not pr:
        raise Fail("no PR number: pass --pr", CANNOT_RUN, "ERROR")
    phase6 = state.setdefault("phase6", {})
    ci = phase6.get("ci") or {}
    if ci.get("sha") != sha or ci.get("status") in FINAL_CI:
        ci = {"sha": sha, "started": time.time()}  # a new watch: a fresh clock
    # Saved before polling, so a watch killed mid-way still counts its time.
    ci["status"] = "pending"
    phase6["ci"] = ci
    st.save(args.dir, state)
    timeout = state["settings"].get("ci_timeout", 30) * 60
    deadline = time.monotonic() + max(args.max_wait, 0)
    ready = epoch((state.get("marks") or {}).get("pr-ready", {}).get("at"))
    while True:
        status, failing, detail = poll_checks(wt, pr, sha, deadline, ready)
        if status == "stale-green":  # only the draft's checks so far
            status = "green" if time.time() - ready > args.grace else "pending"
            detail = ("no check has started since the PR was marked ready; the draft's "
                      "checks are green" if status == "pending" else "")
        elapsed = time.time() - ci["started"]
        if status in ("none", "elsewhere") and elapsed > args.grace:
            status = "unavailable"
        if status in ("green", "red", "unavailable", "conflict") or elapsed > timeout:
            break
        left = deadline - time.monotonic()
        if left <= 0:
            break
        time.sleep(min(max(args.interval, 1), left))
    if status not in ("green", "red", "unavailable", "conflict") and elapsed > timeout:
        status = "timeout"
    ci["status"] = "pending" if status in ("none", "elsewhere") else status
    ci["failing"], ci["seq"] = failing, st.seq(state)
    phase6["ci"] = ci
    st.save(args.dir, state)
    if status == "green":
        emit(args.json, "GREEN", f"all checks passed on {sha[:12]}")
        return 0
    if status == "red":
        emit(args.json, "RED", f"checks failed on {sha[:12]}", failing=failing)
        return FAILED
    if status == "unavailable":
        what = (detail if detail.startswith("the PR's head") else
                "no checks reported after the grace period")
        emit(args.json, "UNAVAILABLE", f"{what}: CI can't be watched for {sha[:12]}: "
             "run `next`; the main gate shows CI as not monitored — never assume green",
             detail=detail)
        return EXIT_UNAVAILABLE
    if status == "conflict":
        name = (state.get("repo") or {}).get("base")
        base, ref = name or "its base", name or "<base>"
        emit(args.json, "CONFLICT", f"PR #{pr} conflicts with its base {base}, so GitHub "
             f"runs no pull_request checks on it and CI can't report on {sha[:12]}. "
             f"Run `next`: it merges origin/{ref} into the branch itself (a merge commit, "
             "never a rebase or a force-push), the coder resolves any conflict, and the "
             "merge is re-checked before it is pushed. You merge and edit nothing "
             "yourself — never assume green", detail=detail)
        return EXIT_UNAVAILABLE
    if status == "timeout":
        emit(args.json, "TIMEOUT", f"CI still running for {sha[:12]} after "
             f"{timeout // 60} min: run `next`; the main gate shows CI as not monitored "
             "— never assume green", pending=failing, detail=detail)
        return EXIT_PENDING
    emit(args.json, "PENDING", "CI still running: run `next`, which watches again", pending=failing,
         detail=detail)
    return EXIT_PENDING


def watched_commit(wt, sha=None):
    """The full id of the commit to watch: `sha`, or the local HEAD."""
    if not sha:
        return git(wt, "rev-parse", "HEAD").strip()
    code, out = 1, ""
    if not sha.startswith("-"):  # never read as one of git's options
        code, out, _ = git(wt, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}",
                           check=False)
    if code != 0 or not out.strip():
        raise Fail(f"--sha {sha} names no commit in the worktree", CANNOT_RUN, "ERROR")
    return out.strip()


def gh_poll(cwd, deadline, *args):
    """One bounded gh call for a poll: (code, out, err); a timeout is code 124."""
    left = deadline - time.monotonic()
    code, out, err = gh_json(cwd, *args, timeout=min(max(left, GH_MIN_WAIT), GH_MAX_WAIT))
    if code == 127:
        raise Fail("gh is not installed", CANNOT_RUN, "ERROR")
    return code, out, err


def epoch(stamp):
    """An ISO 8601 time (`...Z` or `+00:00`) as seconds since the epoch, or None."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def poll_checks(cwd, pr, sha, deadline, ready=None):
    """('green'|'red'|'pending'|'none'|'conflict'|'elsewhere'|'stale-green', [lines],
    detail).

    `gh pr checks` reports the PR's head on GitHub, so it counts only once that
    head is `sha`; until then the poll is 'elsewhere' (pending), never another
    commit's result. No check on `sha` is 'conflict' when GitHub says the PR
    conflicts with its base (`mergeable` CONFLICTING), else 'none'. With `ready`
    (when the PR was marked ready, in epoch seconds), all-green checks none of
    which started after it are 'stale-green'.
    """
    code, out, err = gh_poll(cwd, deadline, "pr", "view", str(pr), "--json",
                             "headRefOid,mergeable")
    if code == 124:
        return "pending", [], "gh timed out; still waiting"
    try:
        view = json.loads(out)
        head, mergeable = view.get("headRefOid", ""), view.get("mergeable", "")
    except (ValueError, AttributeError):
        raise Fail(f"gh pr view {pr} failed (exit {code}): {(err or out).strip()}",
                   CANNOT_RUN, "ERROR") from None
    if head != sha:
        return "elsewhere", [], (f"the PR's head is {head[:12] or 'unknown'}, not the "
                                 f"watched commit {sha[:12]} (not pushed yet, or another "
                                 "commit pushed since?)")
    code, out, err = gh_poll(cwd, deadline, "pr", "checks", str(pr), "--json",
                             "name,state,bucket,link,startedAt")
    if code == 124:
        return "pending", [], "gh timed out; still waiting"
    # GitHub runs no pull_request workflow on a PR that conflicts with its base,
    # so no checks there is a conflict at once, not a wait for the grace period.
    none = "conflict" if mergeable == "CONFLICTING" else "none"
    if "no checks reported" in (out + err).lower():
        return none, [], (out + err).strip()
    try:
        checks = json.loads(out)
    except ValueError:
        raise Fail(f"gh pr checks failed (exit {code}): {(err or out).strip()}",
                   CANNOT_RUN, "ERROR") from None
    if not checks:
        return none, [], "no checks"
    buckets = {c.get("bucket", "") for c in checks}
    failed = [f"{c['name']} — {c.get('link', '')}"
              + (" (cancelled)" if c.get("bucket") == "cancel" else "")
              for c in checks if c.get("bucket") in ("fail", "cancel")]
    if failed:
        return "red", failed, ""
    pending = [c["name"] for c in checks if c.get("bucket") == "pending"]
    if pending:
        return "pending", pending, ""
    if buckets <= {"pass", "skipping"}:
        if ready and not any((epoch(c.get("startedAt")) or 0) > ready for c in checks):
            return "stale-green", [], ""
        return "green", [], ""
    return "pending", [c["name"] for c in checks], ""


def gh_cannot_run(code, text, what):
    """Raise CANNOT_RUN when gh itself failed (missing, misused, signed out, offline)."""
    if code == 127:
        raise Fail("gh is not installed", CANNOT_RUN, "ERROR")
    if GH_BROKEN_RE.search(text):
        raise Fail(f"{what} could not run (exit {code}): fix gh (signed in, online, a "
                   f"version with this flag), and read the PR's state before running "
                   f"it again:\n{text[-800:]}", CANNOT_RUN, "ERROR")


def merge_method(cwd):
    code, out, err = gh_json(cwd, "repo", "view", "--json",
                             "squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed")
    if code == 127:
        raise Fail("gh is not installed", CANNOT_RUN, "ERROR")
    try:
        allowed = json.loads(out) if code == 0 else None
    except ValueError:
        allowed = None
    if not isinstance(allowed, dict):
        raise Fail(f"could not read the repo's allowed merge methods with `gh repo view` "
                   f"(exit {code}): {(err or out).strip()[-500:]}", CANNOT_RUN, "ERROR")
    for key, flag in (("squashMergeAllowed", "--squash"),
                      ("mergeCommitAllowed", "--merge"),
                      ("rebaseMergeAllowed", "--rebase")):
        if allowed.get(key):
            return flag
    raise Fail("`gh repo view` says the repo allows no merge method: check gh's access "
               "to the repo", CANNOT_RUN, "ERROR")


def squash_body(description, heading="Summary"):
    """The merge commit's body: `description`'s `## <heading>` section (the one
    the summary was written in: `## Summary`, or the repo's PR template's own,
    such as `## Description`, else `## Summary`, as a description published
    before 5.3 has it), up to the next `## ` heading, trimmed, with each line
    holding a claude.ai session link dropped. Empty when there is neither:
    never the whole description."""
    description = description.replace("\r\n", "\n")
    found = None
    # A PR opened before 5.3 kept its `## Summary` whatever the template asked.
    for name in dict.fromkeys((heading, "Summary")):
        found = found or re.search(rf"^## {re.escape(name)}[ \t]*$(.*?)(?=^## |\Z)",
                                   description, re.MULTILINE | re.DOTALL)
    if not found:
        return ""
    lines = [line for line in found.group(1).splitlines()
             if not SESSION_LINK_RE.search(line)]
    return "\n".join(lines).strip()


def pr_description(cwd, pr):
    code, out, err = gh_json(cwd, "pr", "view", str(pr), "--json", "body")
    text = (out + err).strip()
    if code != 0:
        gh_cannot_run(code, text, "gh pr view")
    try:  # gh always answers `body` when asked: a reply without it is unreadable
        body = json.loads(out)["body"] if code == 0 else None
    except (ValueError, KeyError, TypeError):
        body = None
    if not isinstance(body, str):
        raise Fail(f"could not read PR #{pr}'s description with `gh pr view` (exit "
                   f"{code}), so the squash message can't be built; nothing was "
                   f"merged: {text[-500:]}", CANNOT_RUN, "ERROR")
    return body


def merge_pr(args):
    state = load(args)
    wt = state["worktree"]
    method = merge_method(wt)
    body = []
    if method != "--rebase":  # a rebase merge writes no commit message
        body = ["--body", squash_body(pr_description(wt, args.pr), (state.get(
            "phase6") or {}).get("summary_heading") or "Summary")]
    code, out, err = gh_json(wt, "pr", "merge", str(args.pr), method,
                             "--match-head-commit", args.sha, *body)
    text = (out + err).strip()
    if code != 0:
        gh_cannot_run(code, text, "gh pr merge")  # could not run: not an attempt
        moved = HEAD_MOVED_RE.search(text)
        note_merge(args, state, "head-moved" if moved else "refused")
        if moved:
            raise Fail(f"the PR's head is no longer {args.sha}: re-check the code "
                       f"(check-fresh --ref origin/<branch>) and ask the main gate "
                       f"again.\n{text[-500:]}", FAILED, "HEAD-MOVED")
        raise Fail(f"GitHub refused the merge; report the requirement blocking it "
                   f"and stop, leaving the PR open. Never use --admin.\n{text[-800:]}",
                   EXIT_REFUSED, "REFUSED")
    code, out, err = gh_json(wt, "pr", "view", str(args.pr), "--json", "state")
    try:
        pr_state = json.loads(out).get("state", "") if code == 0 else ""
    except (ValueError, AttributeError):
        pr_state = ""
    phase6 = state.setdefault("phase6", {})
    if not pr_state:
        st.add_note(state, f"gh pr merge succeeded for PR #{args.pr} at {args.sha}, "
                    "but its state could not be read")
        note_merge(args, state, "unknown")  # `next` never offers this merge again
        raise Fail(f"`gh pr merge` succeeded, but `gh pr view {args.pr}` could not read "
                   f"the PR's state (exit {code}): {(err or out).strip()[-500:]}\n"
                   f"Do not merge again: check `gh pr view {args.pr} --json state` and "
                   "report what it says.", CANNOT_RUN, "ERROR")
    if pr_state != "MERGED":
        st.add_note(state, f"PR #{args.pr} queued or set to auto-merge, not merged")
        note_merge(args, state, "queued")
        emit(args.json, "QUEUED", f"PR #{args.pr} is {pr_state}: "
             "report it and stop; don't move Jira")
        return EXIT_QUEUED
    phase6["merged"] = args.sha
    st.add_note(state, f"PR #{args.pr} merged ({method}) at {args.sha}")
    st.save(args.dir, state)
    emit(args.json, "MERGED", f"PR #{args.pr} ({method.lstrip('-')})")
    return 0


def note_merge(args, state, result):
    """Record a merge attempt that did not merge, for `next`."""
    state.setdefault("phase6", {})["merge_attempt"] = {
        "result": result, "sha": args.sha, "seq": st.seq(state)}
    st.save(args.dir, state)


def lint_body(text, state, checklist=True, own=None):
    """The problems in a PR description, which `pr publish` refuses: its form
    problems, then its wording problems (lint_parts)."""
    form, wording = lint_parts(text, state, checklist, own)
    return form + wording


def lint_parts(text, state, checklist=True, own=None):
    """(form problems, wording problems) in a PR description.

    `own` is (everywhere, inside the evidence block): the text the
    orchestrator wrote, which `pr publish` reads off the finished description
    as the lines that are neither generate()'s nor already on the PR
    (cmd_pr.by_hand); None holds the whole description to the wording checks.
    The wording checks read only that text, so what generate() wrote or quotes
    (the workers', the reviews' and the user's words, test names, commands and
    their output, condition titles) is never refused. They find, anywhere in
    it, a `.auto-dev/` path, an absolute worktree or home path, or something
    that looks like a secret; and inside the evidence block (the Assumptions
    to check), one of the run's own condition, finding or mutant IDs,
    "held-out" / "fail-to-pass" / "pass-to-pass", or an evidence tier used as
    one.

    The whole description is checked for its form, which only an edit can
    break: over 60,000 characters (`pr publish` cuts the quoted command output
    first, so only text written by hand is left to shorten), the attribution
    line missing; with `checklist`, a checklist from the repo's PR template
    that lost its items (off once the PR is open, where a person may have
    edited it on GitHub); and in the evidence block (cmd_pr.evidence, between
    its markers; the rest of the description is the repo's form): the block
    missing, a strict heading missing, `Checked at commit <sha>` not naming
    the verified commit; lacking the "Not verified against the running
    system" line generate wrote for a condition SPEC_EVAL.md's Level column
    marks so, or that condition's item in the list of the same name; or
    citing evidence from the running application that is no longer there
    (cmd_pr.evidence_problems: a condition the report says was exercised with
    no valid `autodev.py app` observation on the report's tree, an output or
    listed file gone or changed since the description was generated)."""
    from .cmd_pr import EVIDENCE_RE, NOT_RUNNING_HEADING, checklist_problems, evidence_problems
    problems = []
    if len(text) > BODY_LIMIT:
        problems.append(f"{len(text)} characters, over {BODY_LIMIT} even with the quoted "
                        "command output cut or moved to the output comment: shorten the "
                        "sections written by hand (the summary, the Assumptions to check, "
                        "a template section; or text edited on GitHub)")
    found = EVIDENCE_RE.search(text)
    block = found.group(0) if found else ""
    if not found:
        problems.append("missing the evidence block: its `<!-- auto-dev:evidence -->` and "
                        "`<!-- /auto-dev:evidence -->` lines, and what is between them")
    else:
        for heading in STRICT_HEADINGS:
            if not re.search(rf"^{re.escape(heading)}\s*$", block, re.MULTILINE):
                problems.append(f"missing the strict heading `{heading}`")
    if ATTRIBUTION not in text:
        problems.append("missing the attribution line")
    p6 = state.get("phase6", {})
    checked = CHECKED_RE.search(block)
    verified = p6.get("verified_sha")
    if found and not checked:
        problems.append("missing `Checked at commit <sha>`")
    elif checked and verified and not verified.startswith(checked.group(1)):
        problems.append(f"`Checked at commit {checked.group(1)}` is not the verified "
                        f"commit {verified}")
    mine, words = own if own is not None else (text, block)
    wording = wording_problems(mine, words, state)
    # One of the description's own markers in what the orchestrator wrote
    # would move where the script finds a region (the evidence block's start
    # or end, a quoted region, the closing line).
    if own is not None and MARKER_LINE_RE.search(mine):
        wording.append("holds one of the description's own `<!-- auto-dev… -->` markers: "
                       "drop it")
    # A description written with no evidence yet lists no verdict.
    # Each line as generate writes it: the words elsewhere (a summary
    # sentence, a reason) don't stand in for a condition's own line.
    expected = Counter() if NOT_VERIFIED_YET in block else Counter(
        not_running_lines(state.get("artifact_dir"), state))
    dropped = sum(max(0, n - block.count(line)) for line, n in expected.items())
    if dropped > 0:
        problems.append(f"{dropped} requirement(s) the coder marked `{art.NOT_RUNNING}` "
                        "no longer say so: put the line back under each")
    listed = block.split(NOT_RUNNING_HEADING + "\n", 1)[1].split("\n#", 1)[0] \
        if NOT_RUNNING_HEADING + "\n" in block else ""
    unlisted = sum(expected.values()) - len(re.findall(r"^- \*\*", listed, re.MULTILINE))
    if unlisted > 0:
        problems.append(f"{unlisted} requirement(s) the coder marked `{art.NOT_RUNNING}` "
                        f"are missing from the list under `{NOT_RUNNING_HEADING}`: put "
                        "each item back, with its reason")
    if found and NOT_VERIFIED_YET not in block and state.get("artifact_dir"):
        # The evidence the description cites must still be there, and be the
        # evidence it was generated from: never published on trust.
        problems += evidence_problems(state, state["artifact_dir"])
    if checklist:
        problems += checklist_problems(text, state["worktree"], state.get("settings"))
    return problems, wording


def wording_problems(mine, words, state):
    """What lint_parts' wording checks find: in `mine` (anywhere), a
    `.auto-dev/` path, the worktree's or a home path, something that looks
    like a secret; in `words` (inside the evidence block), one of the run's
    own IDs, a pipeline term or an evidence tier."""
    problems = []
    if ARTIFACTS in mine:
        problems.append("names a .auto-dev/ path, which nobody else can open")
    ids = sorted({m.group(1) for m in ID_USE_RE.finditer(words)}
                 & run_ids(state.get("artifact_dir")))
    if ids:
        problems.append(f"uses a condition or finding ID: {', '.join(ids[:5])}")
    for pattern, what in ((TERMS_RE, "a pipeline term"),
                          (TIER_RE, "an evidence tier")):
        hits = sorted({m.group(0) for m in pattern.finditer(words)})
        if hits:
            problems.append(f"uses {what}: {', '.join(hits[:5])}")
    for path, what, whole in ((state["worktree"], "the worktree's absolute path", True),
                              (os.path.expanduser("~"), "a home directory", False)):
        if path_shown(mine, path, whole):
            problems.append(f"shows {what}; replace it with `.` or `~`")
    secrets = looks_secret(mine)
    if secrets:
        problems.append(f"{len(secrets)} line(s) look like a secret; drop them")
    return problems


def not_running_lines(artifact_dir, state=None):
    """The line the PR description carries under each condition it marks as not
    verified against the running system, as cmd_pr.level_line writes it from
    SPEC_EVAL.md's Level column (none with no report yet, or one that can't be
    read). The reason is in the list under cmd_pr.NOT_RUNNING_HEADING."""
    if not artifact_dir:
        return []
    from .cmd_pr import NOT_RUNNING_LEAD, level_line, unverified
    root = Path(artifact_dir)
    try:
        rows = {r["#"].strip(): r for r in art.spec_eval(root / "SPEC_EVAL.md")["rows"]}
        conditions = art.spec_conditions(root / "PLAN.md")
    except art.ArtifactError:
        return []
    waived = unverified(state, root) if state else set()
    lines = [level_line(c, rows[c["id"]], c["id"] in waived)
             for c in conditions if c["id"] in rows
             and rows[c["id"]]["Verdict"].strip().lower() != "manual"]
    return [line for line in lines if line.startswith(NOT_RUNNING_LEAD)]


def quoted_digests(text):
    """The digest of each quoted region in a description generate() wrote."""
    return {hashlib.sha256(m.group(0).encode()).hexdigest()
            for m in QUOTED_RE.finditer(text)}


def run_ids(artifact_dir):
    """The condition, finding and mutant IDs this run's artifacts define."""
    ids = set()
    if not artifact_dir or not Path(artifact_dir).is_dir():
        return ids
    root = Path(artifact_dir)
    for name in ID_SOURCES:
        try:
            text = (root / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        ids.update(next(g for g in m.groups() if g) for m in ID_DEF_RE.finditer(text))
    for folder in ("acceptance/base-run", "evidence"):  # P1.txt, PS1.txt
        if (root / folder).is_dir():
            ids.update(f.stem for f in (root / folder).iterdir()
                       if f.suffix == ".txt" and re.fullmatch(ID_FORM, f.stem))
    return ids


def path_shown(text, path, whole=False):
    """Whether `text` holds `path` as a path prefix: at a boundary and followed
    by `/`, or (`whole`) also ending there, as the worktree's own path can."""
    path = (path or "").rstrip("/")
    if not path:
        return False
    end = r"(?:/|(?![\w.-])|\.(?!\w))" if whole else "/"
    return re.search(rf"(?<![\w.~/-]){re.escape(path)}{end}", text) is not None


REFUSED_REMOVAL = "git refused the removal"
PARTIAL_REMOVAL = "git removed part of the worktree"


def registered(main_checkout, wt):
    """Whether `git worktree list` from the main checkout still names `wt`."""
    code, out, _ = git(main_checkout, "worktree", "list", "--porcelain", check=False)
    want = Path(wt).resolve()
    return code == 0 and any(Path(line[len("worktree "):]).resolve() == want
                             for line in out.splitlines() if line.startswith("worktree "))


def left_in_place(main_checkout, wt):
    """Whether a removal git refused left the worktree as it was: still
    registered, with the run's state.json in it."""
    return registered(main_checkout, wt) and (Path(wt) / ".auto-dev" / "state.json").is_file()


def what_is_left(wt, shown=10):
    """The top-level entries still at `wt`, or that nothing is."""
    try:
        names = sorted(p.name for p in Path(wt).iterdir())
    except OSError:
        return f"nothing at {wt}"
    if not names:
        return f"the empty folder {wt}"
    more = f" and {len(names) - shown} more" if len(names) > shown else ""
    return f"{', '.join(names[:shown])}{more} in {wt}"


def record_kept(artifact_dir, state, reason):
    """Record the cleanup gate `keep`: the run is finished (st.cleanup_pending),
    so `next` no longer gives `cleanup-worktree`. Where git left a .auto-dev/
    that takes no new file (it stopped there, at a read-only folder), state.json
    is rewritten in place instead. The error when neither write worked, else None."""
    state["gates"].append({"gate": "cleanup", "choice": "keep", "reason": reason,
                           "at": st.now(), "seq": st.seq(state)})
    try:
        st.save(artifact_dir, state)
    except OSError:
        try:
            st.path_of(artifact_dir).write_text(
                json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        except OSError as exc:
            return exc
    return None


def cleanup_worktree(args):
    state = load(args)
    main_checkout, wt = state["repo"]["main_checkout"], state["worktree"]
    if state["repo"].get("adopted"):
        raise Fail(f"{wt} is the user's own worktree (the run started in it); "
                   "auto-dev never removes it", FAILED, "REFUSED")
    code, out, err = git(main_checkout, "worktree", "remove", wt, check=False)
    if code != 0 and not left_in_place(main_checkout, wt):
        # git deleted part of the tree (ignored files don't stop it), stopped at
        # the first entry it could not delete and unregistered the tree.
        gone = "" if registered(main_checkout, wt) else " and unregistered it"
        detail, left = (err or out).strip(), what_is_left(wt)
        if not st.path_of(args.dir).is_file():
            # Saving state now would make .auto-dev/ again outside a worktree.
            raise Fail(f"git removed part of {wt}{gone}, its run state with it; what "
                       f"is left: {left}. Nothing was recorded: tell the user, who "
                       f"removes what is left by hand:\n{detail}", FAILED, "REFUSED")
        # git stopped before it deleted state.json: record the worktree kept
        # there, or every later `next` gives this command again.
        failed = record_kept(args.dir, state, PARTIAL_REMOVAL)
        recorded = (f"but could not be updated ({failed}), so `next` gives this "
                    "command again" if failed else "and now records the worktree as "
                    "kept, so the run is finished")
        raise Fail(f"git removed part of {wt}{gone}; the run's state "
                   f"({Path(args.dir).name}/) is still there {recorded}; what is "
                   f"left: {left}. Tell the user, who removes what is left by hand:"
                   f"\n{detail}", FAILED, "REFUSED")
    if code != 0:
        # The removal won't happen: the worktree is kept, so the run is finished
        # (st.cleanup_pending) and `next` no longer gives this command.
        state["gates"].append({"gate": "cleanup", "choice": "keep", "reason": REFUSED_REMOVAL,
                               "at": st.now(), "seq": st.seq(state)})
        st.save(args.dir, state)
        raise Fail(f"git refused to remove {wt}; leave it in place and report what is "
                   f"there:\n{(err or out).strip()}", FAILED, "REFUSED")
    emit(args.json, "REMOVED", wt)
    return 0
