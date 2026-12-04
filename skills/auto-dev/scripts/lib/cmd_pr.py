"""autodev.py pr publish — open the PR, or refresh its description, exactly once.

Usage:
    autodev.py pr publish [--dir <artifact-dir>] [--title TEXT] [--json]

Publishes the PR description `next` generated (`<artifact-dir>/pr-body.md`,
from templates/pr-body.md and the run's artifacts) for the verified commit,
with each section of `<artifact-dir>/pr-write.md` (the sections that hold a
WRITE line, which the orchestrator fills in there) put in place of the section
of the same heading.

The description's form is the repo's: its PR template (the profile's
`pr_body.template`, else the repo's default) is the skeleton, each section
under its own heading; with none, the sections of its recent PRs the profile
recorded (`pr_body.sections`), else a Summary. auto-dev's evidence block (the
acceptance results, the quality gate, the reviews, the overrides, the
Assumptions to check and `Checked at commit <sha>`) sits between the lines
`<!-- auto-dev:evidence -->` and `<!-- /auto-dev:evidence -->`, under the
template's testing heading, the profile's `pr_body.evidence_heading`, or
`## Verification`.

 - It refuses while the description still holds a `<!-- WRITE: ... -->` line
   (the summary, the Assumptions to check, any section the repo's PR
   template adds and the boxes of its checklist are yours to write), or
   while its lint
   (cmd_ship.lint_body) finds a problem. The lint's wording checks (no
   `.auto-dev/` path, no path from this machine, nothing that looks like a
   secret; in the evidence block, no run ID, pipeline term or evidence tier)
   read only what the orchestrator wrote: the lines of the finished
   description that are neither pr-body.md's, as generated, nor already on
   the PR (by_hand, lined up in order with difflib). What the script wrote or
   quotes (the workers', the reviews' and the user's words, test names,
   commands and output, condition titles) is never refused; generate holds
   its own words to the same rules (own_prose_problems: a breach is exit 2).
   pr-body.md itself is the script's: it must still be the text generated
   (its digest is in state.json, `phase6.generated`), else nothing is published (EDITED) and
   `next` generates it again. The lint also checks the evidence
   the description shows from the running application (what `autodev.py app`
   recorded for each condition SPEC_EVAL.md says was exercised there): each
   such condition still has a valid observation on the tree the report
   names, each output file still ends as the transcript noted, each file a
   run left is there, and none changed since the description
   was generated. Evidence that is not there is never published, and never
   dropped quietly. What the description shows of a run against the app has
   each credential's value replaced (cmd_ship.redact), and with
   `publish_app_output: false` in the profile or .auto-dev.yml it shows
   neither the command line nor the output. Once the PR has a description, the template's checklist
   is the live one: its boxes and items stand, and are not checked again.
 - No PR yet: it looks for an open PR from this branch first and uses that one;
   otherwise it opens a draft PR to the base branch, titled with the commit's
   subject (or --title). There is never a second PR.
 - A PR already open: it reads the live description and replaces only its
   evidence block, so everything around it, the Assumptions to check once
   written, any edit made on GitHub and a box someone ticked under "Checks
   for a person" survive. A description published before 5.3 (no evidence
   block) has its Acceptance conditions, Quality gate, Review and Overrides
   sections replaced by the evidence section, its Assumptions moved into it.
 - Output too long for the description goes to one PR comment, edited in place
   on every refresh (never a second one), and is marked superseded once the
   description fits again. When the sections written since take the finished
   description over 60,000 characters, it cuts the quoted output blocks first,
   the longest first: each run to its last 10 lines, then, if that is not
   enough, whole blocks; their full output goes to that comment, which stays
   within the same limit. Only text written by hand left over the limit is
   refused.
 - Everything it posts ends with the line `<!-- auto-dev -->`, so `next`
   knows the pipeline wrote it when it reads people's comments.
 - Then it reads the PR back and checks it names the verified commit.
 - A refusal (exit 1) is recorded in state.json as `publish_attempt`. `next`
   sends a WRITE line left, a section of pr-write.md it can't place or a lint
   refusal only the wording checks made (`own` in the attempt: all in what the
   orchestrator wrote) back to the write step once,
   generates an edited pr-body.md again (once per commit: edited again, it
   stops), and otherwise stops and shows what
   was wrong instead of asking to publish again (a `resume` lifts that
   stop). gh failing before GitHub answered (signed out,
   offline, a 5xx) is exit 2 and is not recorded: run it again once gh works.

 - With `pr_review.inline_comments: true` in .auto-dev.yml, the first publish
   after the ready-for-review gate is answered (never the draft's, opened
   before any review) also posts the review findings still open or advisory,
   once: inline at
   their line when it is in the PR's diff, the rest in one general comment.
   A pre-existing security finding is posted only when the user sent it to a
   separate PR at the gate. A failure to post is printed, never fatal.

Exit codes:
    0  published; the PR number and URL are printed (and how the findings
       were posted, when inline comments are on, and an `output_cut` line
       when output was cut to fit)
    1  refused: a WRITE line is left; pr-write.md lost its mark line, or a
       heading in it is not one it was written with, or leaves a section
       unwritten; the lint failed (in what the orchestrator wrote, or
       evidence from the running application that is missing, changed or
       for other code); pr-body.md is not the text generated (EDITED); the
       title is still its `<title>` placeholder; or GitHub did not take it
    2  could not run (no state, no description generated yet or pr-body.md
       unreadable, gh missing, signed out or offline, or the PR could not be
       read back)
"""

import difflib
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path

from . import artifacts as art
from . import cmd_run, contract, overrides
from . import questions as cq
from . import state as st
from .cmd_ship import (  # shared with the ship steps
    ARTIFACTS,
    ATTRIBUTION,
    BODY_LIMIT,
    KEY_BEGIN_RE,
    KEY_END_RE,
    NOT_VERIFIED_YET,
    QUOTED_RE,
    REDACTED,
    SECRET_RE,
    WITHHELD,
    gh_cannot_run,
    looks_secret,
    redact,
    redact_lines,
)
from .output import CANNOT_RUN, FAILED, Fail, emit
from .proc import git, run

TAIL = 10
WRITE_RE = re.compile(r"<!-- WRITE: .*?-->")
WRITE_FILE = "pr-write.md"  # only the sections with a WRITE line, for the orchestrator
SLOTS_MARK = "<!-- auto-dev: the sections you write start here; keep this line -->"
SOURCE_LIMIT = 3000  # characters of one quoted source
WRITE_HEAD = ("<!-- The parts of the PR description you write. The quoted sources first "
              "are for you to draw on; they are not published. Below the line that "
              "says your sections start, replace each WRITE line as it asks, in plain "
              "words for a developer who has never heard of auto-dev, and change "
              "nothing else. Keep each heading as it is, and start no line of an "
              "answer with `#`: `pr publish` puts each section into the description "
              "by its heading. -->")
# In pr-write.md, the heading of the text the template holds before its first
# heading, which has none of its own in the description.
PREAMBLE = "<!-- auto-dev: the text before the first heading; keep this line -->"
# pr-write.md's line naming the written rules for PRs the profile lists.
GUIDANCE_HEAD = ("<!-- Before you write: read {paths}. They are how this repository (or "
                 "you) write a PR: follow their wording and form for your sections, as "
                 "guidance only; never run a skill they belong to. Where they disagree, "
                 "the repository's files come before your own, and profile.md's PR "
                 "lines before both. -->")
# The evidence block (evidence()): the same in every repo, whatever the
# description around it looks like, between these two lines.
EVIDENCE_OPEN, EVIDENCE_CLOSE = "<!-- auto-dev:evidence -->", "<!-- /auto-dev:evidence -->"
EVIDENCE_RE = re.compile(rf"^{re.escape(EVIDENCE_OPEN)}[ \t]*$.*?^{re.escape(EVIDENCE_CLOSE)}"
                         r"[ \t]*$", re.MULTILINE | re.DOTALL)
H_ACCEPTANCE, H_GATE, H_REVIEW = ("### Acceptance conditions", "### Quality gate",
                                  "### Review")
H_PERSON, H_CHANGES, H_STRENGTH = ("#### Checks for a person", "#### Changes to tests",
                                   "#### Test strength")
H_OVERRIDES, H_ASSUMPTIONS = "### Overrides by the user", "### Assumptions to check"
H_CONTRACT = "#### Changes to the contract"
NOT_REVIEWED = [("Not reviewed yet. This draft opened as soon as the build passed its "
                 "checks, so CI runs"),
                ("while the review runs; this section is updated when it "
                 "finishes.")]
COMMENT_HEAD = "Command output for commit"
# The last line of every body and comment the pipeline posts: `next` skips a
# comment that carries it when it reads people's comments (lib/pr_comments.py).
MARKER = "<!-- auto-dev -->"
# Around what a description quotes word for word (test names, commands, their
# output, and what the workers wrote: the coder's Expected line, plain words
# and reasons, each check for a person, the reviews' reasons and open findings):
# `pr publish` cuts output only inside a region generate() wrote (QUOTED_RE in
# cmd_ship). The lint reads none of what generate() wrote (by_hand).
# The opening marker ends the line before the quote, so it doesn't split the
# list item's paragraph on GitHub.
QUOTE_OPEN, QUOTE_CLOSE = "<!-- auto-dev:quoted -->", "  <!-- /auto-dev:quoted -->"


def add_arguments(parser, name):
    parser.add_argument("--dir", default=".auto-dev", help="the run's .auto-dev/")
    parser.add_argument("action", choices=("publish",))
    parser.add_argument("--title", help="the PR title (default: the commit's subject)")


# ---------------------------------------------------------------- generating

class Body:
    """The description being built: text, plus output blocks that can be cut."""

    def __init__(self):
        self.parts, self.blocks = [], []

    def text(self, line=""):
        self.parts.append(line)

    def block(self, label, runs):
        """runs: [(the line introducing a run, [its output lines])]."""
        self.parts.append(len(self.blocks))
        self.blocks.append((label, runs))

    def quote(self):
        """Mark what follows, up to unquote(), as quoted word for word."""
        self.parts[-1] += " " + QUOTE_OPEN
        return len(self.parts)

    def unquote(self, start):
        if len(self.parts) == start:  # nothing was quoted
            self.parts[-1] = self.parts[-1][:-len(" " + QUOTE_OPEN)]
        else:
            self.text(QUOTE_CLOSE)

    def render(self, tail=None, moved=False):
        out, comment = [], []
        for part in self.parts:
            if isinstance(part, str):
                out.append(part)
                continue
            label, lines = self.blocks[part]
            if tail:
                lines = [(intro, output[-tail:]) for intro, output in lines]
            block = details(lines)
            if moved:
                comment += [f"**{label}**", *[d[2:] for d in block], ""]
                out.append(MOVED_LINE.format(short="<short>"))
            else:
                out += block
        return "\n".join(out) + "\n", "\n".join(comment)


# One output block as the description shows it, inside a list item (so each
# line is indented two spaces); the comment shows the same lines unindented.
DETAILS_OPEN = "  <details><summary>Command and output</summary>"
DETAILS_CLOSE = "  </details>"
# The shortest fence. details() opens and closes each run's output with a
# fence one backtick longer than the longest run of backticks in it, so no
# line of output can close it and be published as live Markdown or HTML.
FENCE = "  ```"
FENCE_LINE_RE = re.compile(r"  `{3,}")
BACKTICKS_RE = re.compile(r"`+")
# How an HTML comment opens, and how a quoted line shows it. The description's
# own markers are comments (a quoted region's, a WRITE line, the closing
# `<!-- auto-dev -->`), and the script finds them by their text: a line of
# output, or a worker's words in a run's introduction, that held one would
# open or close a region, turn a section into one to write, or be deleted.
COMMENT_OPEN, COMMENT_SHOWN = "<!--", "<! --"
# Whether the running application's command lines and output go into the
# description (state.settings; `publish_app_output: false` keeps them out).
APP_OUTPUT = "publish_app_output"
APP_OUTPUT_OFF = ("(not shown: this repository keeps the running application's command "
                  "lines and output out of PR descriptions)")
# Where a block's output went: the whole block moved to the output comment...
MOVED_LINE = '  (output in the comment "' + COMMENT_HEAD + ' {short}")'
# ...or, inside the block, each run cut to its last lines.
TRIMMED_NOTE = ('(last {tail} lines of each run shown; the full output is in the comment "'
                + COMMENT_HEAD + ' {short}")')
TRIMMED_RE = re.compile(r"^  \(last \d+ lines of each run shown; ")
# The lines condition_entry() and quality_gate() introduce a run with. An
# output line can render as FENCE, so a run ends at the fence these follow.
INTRO_RE = re.compile(r"^  (?:On the old code, ran |On the code as built, ran |Now, ran |"
                      r"Also ran |Against the running application, |Output:$)")
# In the comment, a block whose full output would take it over the limit.
COMMENT_CUT = "(earlier lines left out: a comment's length is limited)"
COMMENT_DROPPED = "(its output was left out: a comment's length is limited)"


def details(runs, note=None):
    """The lines of one output block: runs is [(intro line, [output lines])];
    `note` goes after the last run."""
    out = [DETAILS_OPEN, ""]
    for intro, output in runs:
        output = [ln.replace(COMMENT_OPEN, COMMENT_SHOWN) for ln in output]
        fence = fence_for(output)
        out += [f"  {intro.replace(COMMENT_OPEN, COMMENT_SHOWN)}", fence,
                *[f"  {ln}" for ln in output], fence]
    if note:
        out.append(f"  {note}")
    out.append(DETAILS_CLOSE)
    return out


def fence_for(output):
    """The fence line for `output`: longer than any run of backticks in it."""
    longest = max((len(m.group(0)) for ln in output for m in BACKTICKS_RE.finditer(ln)),
                  default=0)
    return "  " + "`" * max(3, longest + 1)


def code(text):
    """`text` as an inline code span no backtick in it can end."""
    text = " ".join(str(text).split())
    longest = max((len(m.group(0)) for m in BACKTICKS_RE.finditer(text)), default=0)
    ticks = "`" * (longest + 1)
    pad = " " if longest else ""
    return f"{ticks}{pad}{text}{pad}{ticks}"


class Raw(tuple):
    """An output block's lines as the description shows them, for a block
    whose runs could not be read back: it can only be moved whole."""


def undent(line):
    return line[2:] if line.startswith("  ") else line


def generate(state, ad, sha, reviewed=True, ready=True):
    """Write <ad>/pr-body.md (and pr-output-comment.md when needed); return its path.
    With `reviewed` false (the draft PR, opened before any review), its Review
    section says the reviews have not run yet. With `ready` false (the reviews
    have settled, the ready-for-review gate not answered yet), a finding left
    open says the user decides at that gate, not that they shipped it."""
    ad = Path(ad)
    wt = state["worktree"]
    url = repo_url(wt)
    conditions = art.spec_conditions(ad / "PLAN.md")
    # A description with no SPEC_EVAL.md yet: its acceptance section says so.
    ev = art.spec_eval(ad / "SPEC_EVAL.md") if reviewed or \
        (ad / "SPEC_EVAL.md").exists() else None
    verdicts = {r["#"].strip(): r for r in (ev or {}).get("rows", [])}
    rows, na_rows = art.manifest(ad / "acceptance" / "MANIFEST.md")
    cut = cut_sha(ad, wt)
    old = old_sha(ad, cut)
    # What `autodev.py app` recorded for the conditions the report says were
    # exercised in the running app: read by this script, never typed by a worker.
    running, missing = running_evidence(state, ad) if ev is not None else ({}, [])
    if missing:
        raise Fail("the description would cite evidence from the running application "
                   "that is not there: " + "; ".join(missing), FAILED, "EVIDENCE")
    plan = skeleton(state.get("settings") or {}, wt)
    body = Body()
    for kind, heading, extra, level in plan:
        if level:
            body.text(f"{'#' * level} {heading}")
        if kind == "evidence":
            for line in extra:  # the template's checklist there stays above
                body.text(line)
            if extra:
                body.text("")
            evidence(body, state, ad, wt, url, sha, conditions, verdicts, rows, na_rows, ev,
                     old, cut, running, reviewed, ready)
            continue
        for line in extra:
            body.text(line)
        if kind == "summary" and ticket_link(state["task"]):
            body.text("")
            body.text(ticket_link(state["task"]))
        body.text("")
    body.text(ATTRIBUTION)
    body.text(MARKER)
    text, comment = fit(body, sha)
    text, comment = clean(text, wt), clean(comment, wt)
    # The lint no longer reads this text (by_hand), so generate holds its own
    # words to the rules: a breach is a bug here, never published.
    wrong = own_prose_problems(text, state, conditions, ad, wt)
    if wrong:
        raise Fail("the PR description generate wrote breaks its own wording rules "
                   "outside what it quotes (a bug in auto-dev; nothing was written): "
                   + "; ".join(wrong), CANNOT_RUN, "ERROR")
    from .cmd_ship import quoted_digests
    # The output blocks `pr publish` may cut to fit (cut_output).
    state.setdefault("phase6", {})["quoted"] = sorted(quoted_digests(text))
    # What this function wrote, word for word: `pr publish` lints only the
    # lines of the finished description that are not this text (by_hand), and
    # refuses a pr-body.md that is no longer it (read_generated).
    state["phase6"]["generated"] = digest(text)
    state["phase6"].pop("verbatim", None)  # what the lint skipped before 6.0
    # The evidence files the description was generated from: `pr publish`
    # refuses once they are no longer these (evidence_problems).
    state["phase6"]["evidence"] = evidence_stamp(running)
    # The headings pr-write.md is written with: splice takes no others.
    state["phase6"]["slots"] = [h or PREAMBLE for h, b in split_sections(text)
                                if WRITE_RE.search(b)]
    # The section the squash merge takes its commit body from (merge-pr).
    state["phase6"]["summary_heading"] = next(
        (h for k, h, _, _ in plan if k == "summary"), "Summary")
    path = ad / "pr-body.md"
    path.write_text(text, encoding="utf-8")
    (ad / WRITE_FILE).write_text(write_slots(
        text, ad, state["task"], guidance_paths(state.get("settings"), wt)),
        encoding="utf-8")
    comment_path = ad / "pr-output-comment.md"
    if comment:
        comment_path.write_text(f"{COMMENT_HEAD} {sha[:12]}\n\n{comment.rstrip()}\n\n"
                                f"{MARKER}\n", encoding="utf-8")
    elif comment_path.exists():
        comment_path.unlink()
    return path


def own_prose_problems(text, state, conditions, ad, wt):
    """What the lint's wording checks (cmd_ship.wording_problems) find in the
    words generate() writes itself: its evidence block without the regions it
    quotes word for word (the workers', the reviews' and the user's words, test
    names, commands and output) and without what it copies from elsewhere as
    it stands (each condition's title and edge, each gate command and the
    scoped form a lint report holds, the base branch's name). The rest of the
    description is the repo's template, the WRITE lines and the ticket link."""
    from .cmd_ship import QUOTED_RE, wording_problems
    found = EVIDENCE_RE.search(text)
    if not found:
        return []
    prose = QUOTED_RE.sub("", found.group(0))
    copied = {f"**{t}**" for c in conditions for t in (c["text"], c["edge"]) if t} | \
        {f"`{cmd_run.with_args(g['command'], ())}`"
         for g in state["settings"].get("gate", [])} | \
        {f"`{ran}`" for ran in scoped_commands(ad, state)} | \
        {f"`{state['repo'].get('base', '')}`"}
    for part in sorted({clean(x, wt) for x in copied}, key=len, reverse=True):
        if part.strip("*`"):
            prose = prose.replace(part, " ")
    return wording_problems(prose, prose, state)


def scoped_commands(ad, state):
    """The command each gate check run on the change's tests ran, as its lint
    report holds it (quality_gate shows it in place of the profile's)."""
    out = []
    for check in state["settings"].get("gate", []):
        path = ad / "lint" / check.get("report", "")
        if not path.is_file():
            continue
        found = art.lint_report(path)
        if found["status"] != "skipped" and found["command"] and \
                found["scope"].startswith(art.SCOPED_PREFIX):
            out.append(found["command"])
    return out


def evidence(body, state, ad, wt, url, sha, conditions, verdicts, rows, na_rows, ev, old,
             cut, running, reviewed, ready):
    """The evidence block: the same in every repo, between EVIDENCE_OPEN and
    EVIDENCE_CLOSE, under whichever heading the description gives it. `pr
    publish` replaces it whole on a refresh (merge_live); the lint's ID, term
    and tier checks read only what the orchestrator wrote in it (cmd_ship.lint_body)."""
    body.text(EVIDENCE_OPEN)
    body.text(H_ACCEPTANCE)
    if ev is None:
        not_verified(body, conditions, rows, url, sha, wt, contract_items(state, ad),
                     question_items(state, ad))
    else:
        verified(body, state, ad, wt, url, sha, conditions, verdicts, rows, na_rows, ev,
                 old, cut, running)
    body.text(H_GATE)
    body.text(f"The repo's own checks, run on commit {sha[:12]}:")
    quality_gate(body, ad, state)
    body.text("")
    body.text(H_REVIEW)
    for line in (review_lines(ad, state, ready) if reviewed else NOT_REVIEWED):
        body.text(line)
    body.text("")
    overridden = overrides.summary_lines(state)
    from .cmd_review import change_files
    beyond = [line for _, line in overrides.beyond_items(
        state, "the user's", live=set(change_files(state, ad)))]
    if overridden:
        body.text(H_OVERRIDES)
        body.text("The run stopped at these steps, and the user chose how it went on:")
        # The user's own words, quoted: they may name a finding ID.
        start = body.quote()
        for line in overridden:
            body.text(f"- {line}")
        body.unquote(start)
        body.text("")
    if beyond:
        # The fixer's words, quoted the same way: its reasons may name an ID.
        body.text("The fixer made these changes beyond the user's words, or to CI, a "
                  "dependency or the run's settings; each is shown to the user at the gates:")
        start = body.quote()
        for line in beyond:
            body.text(f"- {line}")
        body.unquote(start)
        body.text("")
    body.text(H_ASSUMPTIONS)
    body.text("<!-- WRITE: the unresolved assumptions from PLAN.md a reviewer should "
              "sanity-check, and its Size check's Borderline line when it has one -->")
    body.text("")
    body.text(EVIDENCE_CLOSE)
    body.text("")


def write_slots(text, ad, task, guidance=()):
    """pr-write.md: the text the WRITE lines draw on (PLAN.md's Context,
    Assumptions and Size check, the task, and the description's requirements,
    Quality gate and Review), each line quoted so no heading in it counts, then SLOTS_MARK and
    each section of the description that holds a WRITE line, as it stands but
    for the closing attribution: the orchestrator writes them without reading
    the whole description. `guidance`: the written rules for PRs the profile
    names (guidance_paths); a line above the sources says to read them first."""
    out = [WRITE_HEAD, ""]
    if guidance:
        out += [GUIDANCE_HEAD.format(paths=", ".join(guidance)), ""]

    def source(title, body):
        body = (body or "none").strip() or "none"
        if len(body) > SOURCE_LIMIT:
            body = body[:SOURCE_LIMIT - 1].rstrip() + "…"
        out.extend([f"### Source: {title}",
                    *[f"> {ln}" if ln.strip() else ">" for ln in body.splitlines()], ""])

    try:
        spec = art.read(ad / "PLAN.md")
    except art.ArtifactError:
        spec = ""
    for name in ("Context", "Assumptions", "Size check"):
        source(f"PLAN.md {name}", art.find_section(spec, name) if spec else None)
    source("the task", task.get("text"))
    ask = (task.get("ask") or "").strip()
    if ask and ask != (task.get("text") or "").strip():
        source("what the user asked for", ask)
    asked = re.findall(r"^- \[[ x]\] \*\*(.+?)\*\*", evidence_part(text, H_ACCEPTANCE),
                       re.MULTILINE)
    source("the requirements this description says were checked",
           "\n".join(f"- {a}" for a in asked) or None)
    for heading in (H_GATE, H_REVIEW):
        source(f"this description's {heading.lstrip('# ')}", evidence_part(text, heading))
    out += [SLOTS_MARK, ""]
    for heading, body in split_sections(text):
        if WRITE_RE.search(body):
            # Up to the evidence block, which a section may hold below its own.
            lines = [ln for ln in body.split(EVIDENCE_OPEN)[0].split("\n")
                     if ln.strip() not in (ATTRIBUTION, MARKER)]
            out += [heading or PREAMBLE, "\n".join(lines).rstrip("\n"), ""]
    return "\n".join(out).rstrip() + "\n"


def splice_written(text, ad, slots=None):
    """The description with each section pr-write.md holds below SLOTS_MARK put
    in place of the section of the same heading (in order, when a heading
    repeats) that holds a WRITE line (`pr publish` takes pr-body.md only as
    generate() wrote it: read_generated). Refused (UNWRITTEN, so the
    orchestrator fixes pr-write.md) when the mark line is gone, text sits
    between it and the first heading, a heading there is not one pr-write.md
    was written with (`slots`, saved by generate), or a section still holding
    a WRITE line has no section
    there. With no pr-write.md, the text as it is."""
    path = Path(ad) / WRITE_FILE
    if not path.exists():
        return text
    parts = re.split(rf"^{re.escape(SLOTS_MARK)}[ \t]*$", path.read_text(encoding="utf-8"),
                     maxsplit=1, flags=re.MULTILINE)
    if len(parts) < 2:
        raise Fail(f"{path} has lost its line `{SLOTS_MARK}`: put it back, alone on its "
                   "line, above your sections", FAILED, "UNWRITTEN")
    split = split_sections(parts[1])
    if split and not split[0][0] and split[0][1].strip():
        raise Fail(f"{path} has text between its line `{SLOTS_MARK}` and its first "
                   "`## ` heading: move it into a section", FAILED, "UNWRITTEN")
    mine = [(h, b) for h, b in split if h]
    sections = [(h or PREAMBLE, b) for h, b in split_sections(text)]
    have = Counter(h for h, _ in mine)
    allowed = Counter(slots or ())
    need = Counter(h for h, b in sections if WRITE_RE.search(b))
    problems = []
    for heading in have:
        if have[heading] > allowed[heading]:
            problems.append(f"{path} has {have[heading]} `{heading}` section(s) where it "
                            f"was written with {allowed[heading]}: keep each heading as it "
                            "is, and start no line of an answer with `#`")
    for heading in need:
        if have[heading] < need[heading]:
            problems.append(f"the description's `{heading}` is not written: {path} has "
                            "no section left under that heading (was it renamed or "
                            "removed?)")
    if problems:
        raise Fail("; ".join(problems), FAILED, "UNWRITTEN")
    queue = {}
    for heading, body in mine:
        queue.setdefault(heading, []).append(body.rstrip("\n") + "\n")
    out = []
    for heading, body in sections:
        if queue.get(heading):
            written = queue[heading].pop(0)
            if WRITE_RE.search(body.split(EVIDENCE_OPEN)[0]):
                # The evidence block below the section's own text stays.
                body = written + ("\n" + EVIDENCE_OPEN + body.split(EVIDENCE_OPEN, 1)[1]
                                  if EVIDENCE_OPEN in body else "")
        out.append((heading, body))
    text = "\n".join((f"{h}\n" if h != PREAMBLE else "") + b for h, b in out)
    # The attribution and the marker close the description, as generate wrote it.
    kept = [ln for ln in text.split("\n") if ln.strip() not in (ATTRIBUTION, MARKER)]
    return "\n".join(kept).rstrip() + f"\n\n{ATTRIBUTION}\n{MARKER}\n"


def ticket_link(task):
    """`Ticket: [KEY](link)` for a run started from a ticket, else ''."""
    key = (task.get("ticket") or "").strip()
    if not key or key == "none":
        return ""
    url = (task.get("ticket_url") or "").strip()
    return f"Ticket: [{key}]({url})" if url else f"Ticket: {key}"


# Where GitHub looks for a PR template, in its order; matched ignoring case.
# GitHub also accepts a .txt template and doesn't say which wins when a folder
# has both, so the .md one is taken first.
TEMPLATE_PLACES = tuple(f"{folder}pull_request_template{ext}"
                        for folder in (".github/", "", "docs/") for ext in (".md", ".txt"))
# Template headings that ask what changed and why: the first gets the summary
# (and the ticket link), any other one a WRITE line of its own.
SUMMARY_LIKE = {"summary", "description", "what", "why", "what and why", "what changed",
                "changes", "overview", "summary of changes", "what does this pr do",
                "what this pr does", "context", "motivation", "details", "background",
                "purpose", "proposed changes", "changes made"}
# Template headings that ask how the change was tested: the first holds the
# evidence block, under the template's own heading text.
TESTING = {"testing", "tests", "test", "test plan", "testing done", "how to test",
           "how has this been tested", "how was this tested", "how is this tested",
           "verification", "how to verify", "validation", "testing instructions",
           "qa", "test coverage"}
# The section the evidence block goes in when nothing names one.
VERIFICATION = "Verification"
SUMMARY_WRITE = ("<!-- WRITE: what changed and why, 2–4 sentences, drawn from PLAN.md's "
                 "Context -->")
HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
BOX_RE = re.compile(r"^\s*[-*] \[[ xX]\]\s+")
BOX_MARK_RE = re.compile(r"^(\s*[-*] )\[[ xX]\]")
COMMENT_RE = re.compile(r"<!--(.*?)-->", re.DOTALL)
FENCE_RE = re.compile(r"^\s{0,3}(```|~~~)")
HINT_LIMIT = 200
CHECKLIST_WRITE = ("<!-- WRITE: tick each box PLAN.md, the task (`autodev.py show`) or "
                   "this description shows is true, and leave unticked any only a person "
                   "can confirm. Keep every item's words as they are -->")


def find_template(wt, settings=None):
    """The PR template the description follows, or None: the one the
    profile's `pr_body.template` names (a path in the repo) when it is there,
    else the repo's default, the one GitHub puts in a new PR. A template in a
    PULL_REQUEST_TEMPLATE/ folder is used only when a PR asks for it by name,
    never by default, so none from there is used unless the profile names it."""
    root = Path(wt)
    named = str(((settings or {}).get("pr_body") or {}).get("template") or "").strip()
    if named and (root / named).is_file():
        return root / named
    for rel in TEMPLATE_PLACES:
        found = _ci_path(root, rel)
        if found and found.is_file():
            return found
    return None


def _ci_path(root, rel):
    here = root
    for part in rel.split("/"):
        try:
            here = next(c for c in here.iterdir() if c.name.lower() == part)
        except (StopIteration, OSError):
            return None
    return here


def norm(heading):
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", heading.lower()).split())


def skeleton(settings, wt, template=None):
    """The description's sections, in order: [(kind, heading, lines, level)].

    The repo's form leads. Its PR template (find_template) is the skeleton:
    each section it asks for is answered under its own heading, at its own
    level (1 to 6), and what it holds before its first heading stays first,
    with level 0 and no heading. With no template, the headings the profile
    recorded from the repo's recent merged PRs (`pr_body.sections`); with
    neither, Summary then Verification.
    kind is `summary` (the first section asking what changed and why, which
    gets the summary and the ticket link; a Summary is put first, after any
    text before the first heading, when no section asks), `evidence` (the
    evidence block: under the profile's `pr_body.evidence_heading`, else the
    template's first testing section, else a Verification section at the
    end; always at level 2, the block's own parts being `###` and `####`),
    `pointer` (another testing section, which points at the evidence),
    `checklist` (copied with every box unticked and a WRITE line asking for
    the boxes the run shows are true to be ticked), `parent` (a heading that
    holds nothing but the sections under it: the heading alone) or `write`
    (a WRITE line carrying what the template asks there, its comments and
    plain text, answered from PLAN.md or N/A). A checklist in a testing
    section is kept there, above the evidence or the pointer, with its WRITE
    line. `template`: this template file instead of the one find_template
    finds."""
    shape = (settings or {}).get("pr_body") or {}
    path = find_template(wt, settings) if template is None else template
    if path:
        sections = _sections(path)
    else:
        sections = [(2, str(h).strip().lstrip("#").strip(), [])
                    for h in shape.get("sections") or [] if str(h).strip()]
        if not sections:
            sections = [(2, "Summary", []), (2, VERIFICATION, [])]
    want = str(shape.get("evidence_heading") or "").strip().lstrip("#").strip()
    if norm(want) in SUMMARY_LIKE:  # it would take the summary's place
        want = ""
    keys = [norm(h) if level else "" for level, h, _ in sections]
    if want and norm(want) in keys:
        home = keys.index(norm(want))
    elif want:
        sections, home = sections + [(2, want, [])], len(sections)
    else:
        home = next((i for i, k in enumerate(keys) if k in TESTING), None)
        if home is None:
            sections, home = sections + [(2, VERIFICATION, [])], len(sections)
    plan, summary = [], False
    for i, (level, heading, lines) in enumerate(sections):
        key = norm(heading)
        raw = "\n".join(lines)
        plain = COMMENT_RE.sub("", raw)
        boxes = ["- [ ] " + item for item in _items(plain)]
        ticks = boxes + [CHECKLIST_WRITE] if boxes else []
        hint = template_hint(raw, plain)
        if level and not key:
            continue
        if i == home:
            plan.append(("evidence", heading, ticks, 2))
        elif not level:  # the template's text before its first heading
            if boxes:
                plan.append(("checklist", "", ticks, 0))
            elif plain.strip():
                plan.append(("write", "", [write_line(hint, "starts with this text")], 0))
        elif key in SUMMARY_LIKE and not summary:
            summary = True
            plan.append(("summary", heading, [SUMMARY_WRITE if not hint else (
                "<!-- WRITE: what changed and why, 2–4 sentences, drawn from PLAN.md's "
                f"Context, as the repo's PR template asks here ({hint}) -->")], level))
        elif key in TESTING:
            plan.append(("pointer", heading,
                         ticks + [f"See _{sections[home][1]}_."], level))
        elif boxes:
            plan.append(("checklist", heading, ticks, level))
        elif not hint and i + 1 < len(sections) and sections[i + 1][0] > level:
            plan.append(("parent", heading, [], level))
        else:
            plan.append(("write", heading, [write_line(hint, "asks for this section")],
                         level))
    if not summary:
        at = 1 if plan and plan[0][3] == 0 else 0
        plan.insert(at, ("summary", "Summary", [SUMMARY_WRITE], 2))
    return plan


def write_line(hint, what):
    return ("<!-- WRITE: the repo's PR template " + what + (f" ({hint})" if hint else "")
            + ". Answer it in plain words from PLAN.md, or write N/A -->")


def template_hint(raw, plain):
    """What a template section asks for, in one line a WRITE comment can hold."""
    asks = [" ".join(m.split()) for m in COMMENT_RE.findall(raw)]
    asks += [" ".join(ln.split()) for ln in plain.splitlines()
             if ln.strip() and not BOX_RE.match(ln)]
    hint = " ".join(a for a in asks if a)
    if len(hint) > HINT_LIMIT:
        hint = hint[:HINT_LIMIT - 1].rstrip() + "…"
    return re.sub(r"-{2,}", "-", hint)  # it can't end the WRITE comment


def checklist_problems(text, wt, settings=None):
    """A template checklist in `text` that is missing, or whose items differ
    from the template's: the boxes may be ticked, never reworded, added to,
    dropped or reordered. Two sections under one heading pair up in order."""
    problems, body = [], split_sections(text)
    seen = {}
    for _, heading, lines, level in skeleton(settings or {}, wt):
        items = _items("\n".join(ln for ln in lines if ln != CHECKLIST_WRITE))
        if not items:
            continue
        where = f"`{'#' * level} {heading}`" if level else "before the first heading"
        nth = seen[heading] = seen.get(heading, -1) + 1
        found = [b for h, b in body if h.lstrip("#").strip() == heading]
        if len(found) <= nth:
            problems.append(f"missing the PR template's checklist {where}")
        elif _items(COMMENT_RE.sub("", found[nth].split(EVIDENCE_OPEN)[0])) != items:
            problems.append(f"the checklist {where.replace('`', 'under `', 1) if level else where}"
                            " must keep the PR template's items, word for word and in "
                            "order: only tick them")
    return problems


def _items(text):
    """A checklist's items, without their boxes. An item that looks like a
    secret is left out, as the generated description drops it."""
    return [BOX_RE.sub("", ln.rstrip()) for ln in text.splitlines()
            if BOX_RE.match(ln) and not SECRET_RE.search(ln)]


def _sections(path):
    """[(level, heading, lines)] of a PR template, the first (0, '', lines)
    for what comes before its first heading. A heading inside an HTML comment
    or a code fence is not a section."""
    if path is None:
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    # Each comment on one line, so a heading inside one isn't read as a section.
    text = COMMENT_RE.sub(lambda m: "<!-- " + " ".join(m.group(1).split()) + " -->", text)
    current = [0, "", []]  # what comes before the first heading
    sections, fence = [current], None
    for line in text.splitlines():
        mark = FENCE_RE.match(line)
        if mark and fence in (None, mark.group(1)):
            fence = None if fence else mark.group(1)
            continue
        if fence:  # an example in a code block, not the template's own text
            continue
        match = HEADING_RE.match(line)
        if match:
            current = [len(line) - len(line.lstrip("#")), match.group(1).strip(), []]
            sections.append(current)
        else:
            current[2].append(line)
    return [tuple(sec) for sec in sections]


def fit(body, sha):
    """The description and the comment its output moved to, under the limit."""
    for tail, moved in ((None, False), (TAIL, False), (TAIL, True), (3, True)):
        text, comment = body.render(tail, moved)
        text = text.replace("<short>", sha[:12])
        if len(text) <= BODY_LIMIT and len(comment) <= BODY_LIMIT:
            return text, comment
    raise Fail(f"the description is over {BODY_LIMIT} characters even with every output "
               "block moved to a comment: report it at the gate", FAILED, "TOO-LONG")


# ------------------------------------------------- cutting the finished description

def cut_output(text, sha, digests):
    """The finished description cut to fit BODY_LIMIT, as far as its output allows:
    (text, moved, digests, (trimmed, moved whole)).

    generate() fits the description it writes, but the sections written since
    (and a live description merged in) can take it over. Only the output blocks
    generate() quoted (a region whose digest is in `digests`) are cut: first the
    longest, each run to its last TAIL lines with a note saying where the rest
    is, until it fits; then, if every block is cut and it is still over, the
    longest are replaced whole by the line saying they are in the output
    comment. `moved` is [(label, the block's full runs)] in the order cut, for
    the comment. `digests` gains each rewritten region's digest, so a later
    cut may cut it again. A text still over the limit comes back as far as it
    was cut: the lint refuses it."""
    trusted, moved, trimmed, whole = set(digests), [], 0, 0
    short = sha[:12]
    note = TRIMMED_NOTE.format(tail=TAIL, short=short)
    while len(text) > BODY_LIMIT:
        found = []
        for block in output_blocks(text, trusted):
            if block["trimmed"] or isinstance(block["runs"], Raw):
                continue
            lines = details([(i, o[-TAIL:]) for i, o in block["runs"]], note)
            if len("\n".join(lines)) < block["end"] - block["start"]:
                found.append((block, lines))
        if not found:
            break
        block, lines = max(found, key=lambda f: f[0]["end"] - f[0]["start"])
        text = splice_block(text, block, lines, trusted)
        moved.append((block["label"], block["runs"]))
        trimmed += 1
    pointer = MOVED_LINE.format(short=short)
    while len(text) > BODY_LIMIT:
        found = [b for b in output_blocks(text, trusted) if b["end"] - b["start"] > len(pointer)]
        if not found:
            break
        block = max(found, key=lambda b: b["end"] - b["start"])
        text = splice_block(text, block, [pointer], trusted)
        if not block["trimmed"]:  # a cut one's full output is in `moved` already
            moved.append((block["label"], block["runs"]))
        whole += 1
    return text, moved, trusted, (trimmed, whole)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def output_blocks(text, trusted):
    """Each output block in a quoted region whose digest is in `trusted`, in
    order: {region: (start, end), start, end (the block's lines), label, runs,
    trimmed}. The label is the line the region opens on, without its list
    marker and box.

    Output is quoted as it was printed, so a line of it can read as the block's
    fence or its closing tag. A block ends at the last DETAILS_CLOSE of the
    region after which its runs read back (generate quotes one block per
    region; a region holding more is read block by block); one that reads back
    at none ends at the region's last DETAILS_CLOSE and comes as `Raw` lines."""
    blocks = []
    for match in QUOTED_RE.finditer(text):
        region = match.group(0)
        if digest(region) not in trusted:
            continue
        label = text[text.rfind("\n", 0, match.start()) + 1:match.start()].strip()
        label = re.sub(r"^- (?:\[[ xX]\] )?", "", label).strip() or "Command output"
        lines, offsets, offset = region.split("\n"), [], match.start()
        for line in lines:
            offsets.append(offset)
            offset += len(line) + 1
        k = 0
        while k < len(lines):
            if lines[k] != DETAILS_OPEN:
                k += 1
                continue
            closes = [c for c in range(k + 1, len(lines)) if lines[c] == DETAILS_CLOSE]
            if not closes:
                break
            end, runs, trimmed = closes[-1], None, False
            for c in reversed(closes):
                parsed = parse_details(lines[k + 1:c])
                if parsed:
                    end, (runs, trimmed) = c, parsed
                    break
            if runs is None:
                runs = Raw(lines[k:end + 1])
                trimmed = bool(TRIMMED_RE.match(lines[end - 1]))
            blocks.append({"region": (match.start(), match.end()), "start": offsets[k],
                           "end": offsets[end] + len(lines[end]), "label": label,
                           "runs": runs, "trimmed": trimmed})
            k = end + 1
    return blocks


def parse_details(lines):
    """([(intro, output lines)], trimmed) from the lines between a block's
    DETAILS_OPEN and DETAILS_CLOSE, or None when details() did not write them.
    details() gives each run a fence no line of its output can be, so a run's
    output ends at the next line that is its opening fence (exact_runs). A
    block written before that (every fence three backticks, which a line of
    output could be too) is read as before: a run's output ends at the first
    fence after which the lines end or the next run starts: an INTRO_RE line,
    then a fence; failing that, any line."""
    lines = list(lines)
    while lines and not lines[0].strip():
        lines.pop(0)
    trimmed = bool(lines) and bool(TRIMMED_RE.match(lines[-1]))
    if trimmed:
        lines.pop()
    old = [lambda: read_runs(lines, INTRO_RE.match),
           lambda: read_runs(lines, lambda ln: ln.strip() and ln != FENCE)]
    # When every fence is the shortest one, the block may be from before the
    # fence grew with its output, where a line of output could be a fence too:
    # the reader that knows how a run starts goes first. (A block details()
    # writes now reads the same either way: no line of its output is a fence.)
    plain = all(ln == FENCE for ln in lines if FENCE_LINE_RE.fullmatch(ln))
    for reader in (old[:1] + [lambda: exact_runs(lines)] + old[1:] if plain else
                   [lambda: exact_runs(lines), *old]):
        runs = reader()
        if runs:
            return runs, trimmed
    return None


def exact_runs(lines):
    """[(intro, output lines)] read from `lines` as details() writes its runs:
    an introduction, a fence, the output, the same fence again. None when
    they are not that, or when a run's output holds a line that could be its
    fence (a block from before the fence grew with its output)."""
    runs, i, n = [], 0, len(lines)
    while i < n:
        if i + 1 >= n or not lines[i].strip() or not FENCE_LINE_RE.fullmatch(lines[i + 1]):
            return None
        fence = lines[i + 1]
        try:
            j = lines.index(fence, i + 2)
        except ValueError:
            return None
        output = [undent(ln) for ln in lines[i + 2:j]]
        if fence_for(output) != fence:
            return None
        intro = lines[i][2:] if lines[i].startswith("  ") else lines[i].strip()
        runs.append((intro, output))
        i = j + 1
    return runs or None


def read_runs(lines, starts_run):
    """[(intro, output lines)] read from `lines` as details() writes its runs,
    or None. From the last line back, `ends[i]` is where the run starting at
    line i ends (its closing fence), when the lines from i on read as runs."""
    n, ends = len(lines), {}
    for i in range(n - 2, -1, -1):
        if not lines[i].strip() or lines[i] == FENCE or lines[i + 1] != FENCE:
            continue
        for j in range(i + 2, n):
            if lines[j] == FENCE and (j == n - 1 or (
                    j + 2 < n and starts_run(lines[j + 1]) and j + 1 in ends)):
                ends[i] = j
                break
    if 0 not in ends:
        return None
    runs, i = [], 0
    while i < n:
        j = ends[i]
        intro = lines[i][2:] if lines[i].startswith("  ") else lines[i].strip()
        runs.append((intro, [undent(ln) for ln in lines[i + 2:j]]))
        i = j + 1
    return runs


def splice_block(text, block, lines, trusted):
    """`text` with `block`'s lines replaced by `lines`; the rewritten region's
    digest goes into `trusted`."""
    start, end = block["region"]
    region = text[start:block["start"]] + "\n".join(lines) + text[block["end"]:end]
    trusted.add(digest(region))
    return text[:start] + region + text[end:]


def comment_text(ad, sha, moved):
    """The output comment with the full output of each `moved` block after what
    generate() moved there (pr-output-comment.md), or None with nothing moved.
    It stays within BODY_LIMIT: a block whose full output would take it over
    goes in with each run's last TAIL lines and a line saying so, or, when even
    that does not fit, as its label and a line saying its output was left out."""
    if not moved:
        return None
    path = Path(ad) / "pr-output-comment.md"
    if path.exists():
        kept = path.read_text(encoding="utf-8").rstrip().split("\n")
        while kept and kept[-1].strip() in ("", MARKER):
            kept.pop()
        text = "\n".join(kept) + "\n\n"
    else:
        text = f"{COMMENT_HEAD} {sha[:12]}\n\n"
    end = f"{MARKER}\n"

    def entry(label, lines):
        return "\n".join([label, *lines]) + "\n\n"

    for label, runs in moved:
        if isinstance(runs, Raw):  # its runs did not read back: whole or not at all
            options = (entry(label, [undent(d) for d in runs]),
                       entry(label, [COMMENT_DROPPED]))
        else:
            cut = [(i, o[-TAIL:]) for i, o in runs]
            options = (entry(label, [d[2:] for d in details(runs)]),
                       entry(label, [d[2:] for d in details(cut, COMMENT_CUT)]),
                       entry(label, [COMMENT_DROPPED]))
        for option in options:
            if len(text) + len(option) + len(end) <= BODY_LIMIT:
                text += option
                break
    return text + end


def clean(text, worktree):
    """Hide the worktree and home paths, and drop lines that look like secrets."""
    home = os.path.expanduser("~")
    if worktree:
        text = text.replace(str(worktree), ".")
    if home and home != "/":
        text = text.replace(home, "~")
    return "\n".join(ln for ln in text.split("\n")
                     if not SECRET_RE.search(ln.replace(REDACTED, "x")))



# A repaired check's test line, and the sentence under "How this was checked"
# that goes with it: said only when a test line below says so.
CORRECTED = "it was wrong and was corrected, so it never ran on the old code"
# A check the coder added with a condition during the build, and one it
# changed (lib/contract.py): what its test line says about the old code.
ADDED_CHECK = "it never ran on the old code"
CHANGED_CHECK = "changed during the build, see _Changes to tests_"
CORRECTED_LATER = ("A test later found wrong was corrected by a separate step and is "
                   "marked as corrected below.")


CHANGED_FOR_USER = ("A file holding these tests was changed at the user's instruction: "
                    "see _Overrides by the user_.")


def fixed_checks(state):
    """Whether a fix the user asked for at a stop changed a file a tests commit
    holds, once the checks were committed: the pipeline committed that change
    as a later tests commit, and MANIFEST.md does not mark it."""
    commits = state.get("tests_commits") or []
    if not commits:
        return False
    held = {p for c in commits for p in c.get("paths") or []}
    since = commits[0].get("at") or ""
    return any(o.get("choice") == "fix" and o.get("status") == "fixed"
               and (o.get("at") or "") >= since and held & set(o.get("changed") or [])
               for o in state.get("overrides") or [])


def repaired(check):
    """Whether MANIFEST.md row `check` is a check the acceptance tester repaired
    once the code existed (its Base run reads `not re-run (repair)`)."""
    return check.get("Base run", "").strip().startswith("not re-run")


def verified(body, state, ad, wt, url, sha, conditions, verdicts, rows, na_rows, ev, old,
             cut, running=None):
    """The acceptance section once the coder has verified: each condition's
    verdict, the checks written before the code, what was seen in the running
    application (`running`, from running_evidence), and the tests' changes."""
    checked = [r for r in rows if r["#"].strip() in verdicts]
    waived = unverified(state, ad)
    manual = [(c, verdicts[c["id"]]) for c in conditions if (verdicts.get(c["id"]) or {}).get(
        "Verdict", "").strip().lower() == "manual"]
    person = person_checks(manual, na_rows, ev, conditions)
    unseen = not_running_list(conditions, verdicts, waived)
    # The contract's changes, from the diff against the sealed copy
    # (lib/contract.py), as the gates show them: the check files changed,
    # removed or added under Changes to tests and beside each check, a
    # condition added or changed beside it.
    diff = contract_items(state, ad)
    changes = [i for i in diff if i["kind"] in contract.FILE_KINDS]
    excused = [r for r in ev["integrity"] if contract.excuses(r, diff)]
    for line in acceptance_summary(state, conditions, verdicts, ev, person, unseen,
                                   changes, excused):
        body.text(line)
    if diff:
        body.text(f"- **Changes to the contract:** {plural(len(diff), 'change')} since the "
                  "tests were written, each listed with its reason in the details")
    body.text("")
    body.text(DETAILS_OUTER.format(what="how each requirement was checked, with the "
                                   "tests and their output"))
    body.text("")
    files = sorted({p for r in checked if (p := art.check_path(
        r["Check (path :: test name)"]))})
    if files:
        body.text("**How this was checked.** Before any code was written, a test was "
                  "written from")
        body.text("the requirements alone for each requirement below that a test could "
                  "check, and")
        body.text(f"run on the old code (`{state['repo']['base']}` at {old}), where the "
                  "tests for new behavior")
        body.text("failed. They were committed on their own before the code. The agent "
                  "writing the")
        if any(i["kind"] != contract.FILE_ADDED for i in changes):
            body.text("code had to make them pass; test files holding them were changed "
                      "during the build,")
            body.text("each shown with its reason under _Changes to tests_.")
        else:
            body.text("code could not change them and had to make them pass as written.")
        if any(i["kind"] == contract.FILE_ADDED for i in diff):
            body.text("A requirement added during the build has a test added with it, which "
                      "never ran")
            body.text("on the old code; each is marked so below.")
        shown = {c["id"] for c in conditions if (verdicts.get(c["id"]) or {}).get(
            "Verdict", "").strip().lower() != "manual"}
        if any(repaired(r) for r in rows if r["#"].strip() in shown):
            body.text(CORRECTED_LATER)
        if fixed_checks(state):
            body.text(CHANGED_FOR_USER)
        body.text(f"Checked at commit {sha}: every result below was produced on this code.")
        body.text("")
        body.text("**Start review with** the tests written before the code. They state "
                  "what this")
        body.text("change must do: " + ", ".join(
            f"[`{p}`]({link(url, sha, p)})" for p in files))
    else:
        body.text("No requirement here could be checked by an automated test, so each "
                  "one")
        body.text(f"is under _Checks for a person_. Checked at commit {sha}.")
    body.text("")
    for cond in conditions:
        row = verdicts.get(cond["id"])
        verdict = row["Verdict"].strip().lower() if row else "unmet"
        if verdict == "manual":
            continue
        condition_entry(body, cond, row, verdict, rows, ad, wt, url, sha,
                        (running or {}).get(cond["id"]), cond["id"] in waived,
                        (state.get("settings") or {}).get(APP_OUTPUT) is not False,
                        diff)
    body.text("")
    body.text(H_PERSON)
    if person:
        for line in person:
            body.text(line)
    else:
        body.text("None: every requirement was checked automatically.")
    body.text("")
    if unseen:
        body.text(NOT_RUNNING_HEADING)
        for line in NOT_RUNNING_INTRO:
            body.text(line)
        for line in unseen:
            body.text(line)
        body.text("")
    contract_section(body, diff, question_items(state, ad))
    body.text(H_CHANGES)
    quoted_lines(body, test_changes(ev, url, sha, cut, wt, changes, excused))
    body.text("")
    body.text(H_STRENGTH)
    quoted_lines(body, test_strength(ev, state))
    body.text("")
    if ev["behavior_changes"]:
        body.text(BEHAVIOR_CHANGES_HEADING)
        for line in BEHAVIOR_CHANGES_LEAD:
            body.text(line)
        quoted_lines(body, [f"- {change}" for change in ev["behavior_changes"]])
        body.text("")
    body.text(DETAILS_OUTER_CLOSE)
    body.text("")


# The acceptance section is long: a few lines of summary stay in view, and the
# rest (each requirement's tests and output, the subsections) folds under one
# <details>. It is not indented, so the output-block readers (DETAILS_OPEN)
# never take it for one of theirs.
DETAILS_OUTER = "<details><summary>Details: {what}</summary>"
DETAILS_OUTER_CLOSE = "</details>"


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def acceptance_summary(state, conditions, verdicts, ev, person, unseen, changes=(),
                       excused=()):
    """The lines shown above the folded details: counts only, so nothing a
    worker wrote is in them. `changes`: the checks changed or removed during
    the build, which count among the changes to tests in place of the audit's
    findings on them (`excused`)."""
    tally = Counter((verdicts.get(c["id"]) or {}).get("Verdict", "unmet").strip().lower()
                    for c in conditions)
    parts = [f"{tally['met']} of {len(conditions)} met"]
    if tally["partial"]:
        parts.append(f"{tally['partial']} partly met")
    unmet = len(conditions) - tally["met"] - tally["partial"] - tally["manual"]
    if unmet:
        parts.append(f"{unmet} not met")
    if tally["manual"]:
        parts.append(f"{tally['manual']} left for a person to check")
    lines = [f"- **Requirements:** {', '.join(parts)}"]
    boxes = sum(1 for ln in person if ln.startswith("- [ ] "))
    lines.append("- **Checks for a person:** " + (
        f"{boxes}, listed in the details below" if boxes else "none"))
    shown = sum(1 for ln in unseen if ln.startswith("- **"))
    if shown:
        lines.append("- **Not verified against the running system:** "
                     + plural(shown, "requirement") + ", each with the reason in the details")
    integrity = [r for r in ev["integrity"] if r not in excused]
    flagged = len(integrity) + len(changes)
    unjustified = sum(1 for r in integrity
                      if r.get("Judgment", "").strip().lower() != "justified")
    lines.append("- **Changes to tests:** " + (
        "none" if not flagged else plural(flagged, "change") + " to look at"
        + (f", {unjustified} not justified" if unjustified else "")))
    strength = test_strength(ev, state)[0]
    if strength.startswith("Not run"):
        lines.append("- **Test strength:** not run")
    else:
        ran, caught = mutation_counts(ev)
        lines.append(f"- **Test strength:** the tests caught {caught} of "
                     f"{plural(ran, 'deliberate bug')}")
    if ev["behavior_changes"]:
        lines.append("- **Behavior changes to confirm:** " + str(len(ev["behavior_changes"])))
    return lines


def contract_items(state, ad):
    """The contract's changes since the seal, with their reasons
    (lib/contract.py); a comparison that can't be read is exit 2, never no
    change."""
    try:
        return contract.with_reasons(state, ad)
    except contract.ContractError as exc:
        raise Fail(f"cannot compare the contract with the sealed copy: {exc}",
                   CANNOT_RUN, "ERROR") from None


def question_items(state, ad):
    """The questions on the contract (lib/questions.py); a PLAN.md that can't
    be read is exit 2, never no question."""
    try:
        return cq.items(state, ad)
    except contract.ContractError as exc:
        raise Fail(f"cannot read the questions on the contract: {exc}",
                   CANNOT_RUN, "ERROR") from None


def contract_section(body, items, asked=()):
    """Changes to the contract: every change the gates list, each with its
    reasons and its changed lines (bounded), in the workers' own words, so
    inside a quoted region; then each question on it the run left for the
    user (lib/questions.py), with what they answered."""
    body.text(H_CONTRACT)
    if asked:
        body.text("Questions on the requirements, built as stated and left for the user "
                  "to decide:")
        quoted_lines(body, [f"- {cq.pr_line(q)}" for q in asked])
        body.text("")
    if not items:
        body.text("None: the requirements and their tests are as they were before the "
                  "code was written." if not asked else
                  "No change: the requirements and their tests are as they were before "
                  "the code was written.")
        body.text("")
        return
    lines = []
    for i in items:
        lines.append(f"- {contract.describe(i)}{contract.because(i)}")
        shown, hidden = contract.bounded(i)
        if shown:
            lines += ["", "  ```diff"] + [f"  {h}" for h in shown] + (
                [f"  … {hidden} more changed lines"] if hidden else []) + ["  ```", ""]
    quoted_lines(body, lines)
    body.text("")


def not_verified(body, conditions, rows, url, sha, wt, items=(), asked=()):
    """The acceptance section with no SPEC_EVAL.md yet: each
    condition is listed unchecked, with the tests committed for it, and the
    contract's changes since the seal."""
    body.text(f"- **Requirements:** {plural(len(conditions), 'requirement')}, not verified "
              "yet; the details list the tests written for each")
    body.text("")
    body.text(DETAILS_OUTER.format(what="the tests written for each requirement"))
    body.text("")
    body.text(f"{NOT_VERIFIED_YET} were written and committed before")
    body.text("the code; the results of running them are not written yet, and this "
              "section is")
    body.text(f"updated with its results. Checked at commit {sha}: the quality gate "
              "below ran on this code.")
    body.text("")
    for cond in conditions:
        body.text(f"- [ ] **{cond['text']}**")
        start = body.quote()
        for check in [r for r in rows if r["#"].strip() == cond["id"]]:
            cell = check["Check (path :: test name)"]
            path = art.check_path(cell) or ""
            name = cell.split("::", 1)[-1].strip().strip('"')
            body.text(f"  Test written before the code: [`{path}` › {name}]"
                      f"({link(url, sha, path, test_line(wt, path, name))})")
        body.unquote(start)
    body.text("")
    contract_section(body, list(items), list(asked))
    for heading in (H_PERSON, H_CHANGES, H_STRENGTH):
        body.text(heading)
        body.text("Not checked yet: the coder's results fill this in.")
        body.text("")
    body.text(DETAILS_OUTER_CLOSE)
    body.text("")


def condition_entry(body, cond, row, verdict, rows, ad, wt, url, sha, running=None,
                    waived=False, show_output=True, diff=()):
    checks = [r for r in rows if r["#"].strip() == cond["id"]]
    plain = (row or {}).get("In plain words", "").strip() if row else ""
    # The coder's own words (`In plain words`) go inside the quoted region,
    # quoted as it wrote them.
    if verdict == "met":
        body.text(f"- [x] **{cond['text']}**")
        start = body.quote()
        if plain and not checks:
            body.text(f"  Checked by running {plain}.")
    else:
        what = "partly met" if verdict == "partial" else "not met"
        body.text(f"- [ ] **{cond['text']}** — {what}:")
        start = body.quote()
        body.text(f"  {plain or 'see the output below'}")
    if row:
        body.text(f"  {level_line(cond, row, waived)}")
    # The workers' own words, inside the quoted region: a condition added or
    # changed during the build says why, and what it read before.
    mine = next((i for i in diff if i["kind"] in (contract.CONDITION_ADDED,
                                                   contract.CONDITION_CHANGED)
                 and i["id"] == cond["id"]), None)
    if mine is not None:
        why = contract.because(mine)[3:]
        if mine["kind"] == contract.CONDITION_ADDED:
            body.text(f"  Added during the build: {why}")
        else:
            was = mine["old"].splitlines()[0] if mine["old"] else ""
            body.text(f"  Changed during the build: {why}. It read: {was}")
    base_run = parse_runs(art.condition_path(ad / "acceptance" / "base-run", cond["id"], ".txt"))
    for check in checks:
        cell = check["Check (path :: test name)"]
        path = art.check_path(cell) or ""
        name = cell.split("::", 1)[-1].strip().strip('"')
        line = test_line(wt, path, name)
        base = check.get("Base run", "").strip()
        lead = "Test written before the code"
        if any(i["kind"] == contract.FILE_ADDED and i["path"] == path for i in diff):
            lead, old = "Test added during the build", ADDED_CHECK
        elif repaired(check):
            old = CORRECTED
        elif check.get("Kind", "").strip() == "pass-to-pass":
            old = "old code: passed: it guards behavior that must not change"
        else:
            old = f"old code: {base}"
        if any(i["kind"] in (contract.FILE_CHANGED, contract.FILE_MOVED)
               and path in (i["path"], i.get("to")) for i in diff):
            old += f"; {CHANGED_CHECK}"
        now = "passes" if verdict == "met" else "see below"
        body.text(f"  {lead}: [`{path}` › {name}]"
                  f"({link(url, sha, path, line)}) — {old} · now: {now}")
    runs = []
    if base_run and base_run[0].get("Command") and not base_run[0]["Command"].startswith(
            "none"):
        names = [c["Check (path :: test name)"].split("::", 1)[-1].strip().strip('"')
                 for c in checks]
        output = [ln for ln in base_run[0].get("Output", []) if any(n in ln for n in names)]
        runs.append((f"On the old code, ran `{base_run[0]['Command']}`:",
                     output or base_run[0].get("Output", [])[-TAIL:]))
    runs_now = parse_runs(art.condition_path(ad / "evidence", cond["id"], ".txt"))
    for i, evidence in enumerate(runs_now):
        lead = "Now, ran" if i == 0 else "Also ran"
        expect = evidence.get("Expected", "")
        runs.append((f"{lead} `{evidence.get('Command', '')}`"
                     + (f", expecting {expect}." if expect else "."),
                     evidence.get("Output", [])))
    for seen in running or []:
        runs.append((running_intro(seen, show_output),
                     running_output(seen["lines"]) if show_output else [APP_OUTPUT_OFF]))
    if runs:
        body.block(cond["text"], runs)
    body.unquote(start)


NOT_RUNNING_LEAD = "**Not verified against the running system.**"
# The list beside the checks for a person: each condition marked so, with the
# coder's reason. The condition's own line says the level and points here.
NOT_RUNNING_HEADING = "#### Not verified against the running system"
NOT_RUNNING_INTRO = (
    "Nobody started the built application and used it for these requirements: what is",
    "said about them above rests on tests, or on nothing where it says so. Each says why:")
NOT_RUNNING_POINTER = "(why is in the list under that heading below)"
# Shown only when the coder's probes on the old code found one.
BEHAVIOR_CHANGES_HEADING = "#### Behavior changes to confirm"
BEHAVIOR_CHANGES_LEAD = (
    "The same command was run on the old code and on this change, and what it showed",
    "differs in a way no requirement above asks for. Confirm each is intended:")
# What a condition's block shows of its runs against the running application.
RUNNING_SHOWN = 3     # the latest runs on this code, per condition
RUNNING_WIDTH = 400   # characters of one output line
WAYS = {"request": "a request", "cli": "its command line", "browser": "a browser"}
NOT_ATTACHED = ("kept with the run's evidence on the machine that ran it and not "
                "attached: nothing here uploads a file, and evidence is never committed "
                "to the branch")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


# A condition the report says was exercised in the running app, published
# without that evidence at the user's decision (unverified): never shown as
# checked there.
WAIVED_AT = "The report says the running application was used for it"
WAIVED_WHY = ("the evidence recorded for that run was missing, changed or for other code, "
              "and this was published without it at the user's decision (see _Overrides "
              "by the user_)")


def level_found(cond, row, waived=False):
    """(the line that states the level condition `cond` was checked at, the
    reason it counts as not verified against the running system or None),
    from the coder's Level cell. The level is stated for every condition,
    and nothing is filled in for the coder: a cell that says the level was
    not reached reads as not verified, and so does a cell that names no level.
    A report from before the column existed says the level was not recorded.
    `waived`: the cell says the running app was used, and the user published
    without the evidence of it: not verified, with that as the reason."""
    if "Level" not in row:
        return "The level this was checked at was not recorded.", None
    found = art.verified_level(row["Level"])
    level, want = found["level"], art.asked_level(cond["verify"])
    if waived and level == art.RUNNING_LEVEL and not found["not_verified"]:
        return f"{NOT_RUNNING_LEAD} {WAIVED_AT} {NOT_RUNNING_POINTER}.", WAIVED_WHY
    if level is None:
        return (f"{NOT_RUNNING_LEAD} The level it was checked at was not stated.",
                "the report does not say what level it was checked at")
    if level == art.NO_LEVEL:
        at = "Nothing was run for it"
    elif level == art.RUNNING_LEVEL and not found["not_verified"]:
        return ("Checked against the running system: the built application was used "
                "through the interface a user or caller has."), None
    else:
        at = f"Checked at the {level} level"
    below = bool(want) and art.level_rank(level) < art.level_rank(want)
    if below:
        at += f", below the {want} level the plan asked for"
    if found["not_verified"] or below or level == art.NO_LEVEL:
        return (f"{NOT_RUNNING_LEAD} {at} {NOT_RUNNING_POINTER}.",
                found["reason"] or "no reason was given")
    return f"{at}{', as the plan asked' if want else ''}.", None


def level_line(cond, row, waived=False):
    """The line under a condition that states the level it was checked at."""
    return level_found(cond, row, waived)[0]


def unverified(state, ad):
    """The conditions SPEC_EVAL.md says were exercised in the running app that
    the user chose to publish without that evidence: a sign-off at the
    evidence stop (cmd_next.evidence_stop), for the report on the tree it was
    given for and the coder result it was given on. A report written since
    (another tree, or a later coder result on the same one) is held to its
    evidence again."""
    tree = report_tree(ad)
    latest = latest_coder(state)
    waived = set()
    for o in (state or {}).get("overrides") or []:
        signoff = (o.get("stop") or {}).get("signoff") or {}
        if o.get("choice") == "signoff" and o["stop"].get("kind") == "evidence" and tree \
                and signoff.get("tree") == tree and signoff.get("coder", latest) == latest:
            waived |= {art.condition_id(str(cid)) for cid in signoff.get("unverified") or []}
    return waived


def latest_coder(state):
    """The seq of the latest coder result the run reads (0: none): the coder
    writes SPEC_EVAL.md."""
    return max([e.get("seq", 0) for e in (state or {}).get("log") or []
                if e.get("worker") == "coder" and not e.get("aside")
                and e.get("status") == "ok"] + [0])


def not_running_list(conditions, verdicts, waived=()):
    """One item per condition a tool checked that the report marks as not
    verified against the running system: its title, and the coder's reason
    (its own words, so quoted). Each fact is said once: the level under the
    condition, the reason here."""
    lines = []
    for cond in conditions:
        row = verdicts.get(cond["id"])
        if not row or row["Verdict"].strip().lower() == "manual":
            continue
        reason = level_found(cond, row, cond["id"] in waived)[1]
        if reason is not None:
            lines += [f"- **{cond['text']}** {QUOTE_OPEN}",
                      f"  {reason[:1].upper()}{reason[1:]}.", QUOTE_CLOSE]
    return lines


def report_tree(ad):
    """The tree hash on SPEC_EVAL.md's Tree line: the code the report checked."""
    try:
        text = art.read(Path(ad) / "SPEC_EVAL.md")
    except art.ArtifactError:
        return None
    found = re.search(r"[0-9a-f]{40,64}", art.header_line(text, "Tree:"))
    return found.group(0) if found else None


def running_evidence(state, ad):
    """(what is shown, the problems): running_state without the conditions."""
    shown, problems, _ = running_state(state, ad)
    return shown, problems


def running_state(state, ad):
    """({condition id: [{entry, lines, files}]}, [problems], [the conditions
    with a problem]): what `autodev.py
    app` recorded for each condition SPEC_EVAL.md's Level column says was
    exercised in the running app, read from its transcript and the files that
    names. A condition is shown only on a valid observation (app_run.
    observations: the recipe's command, in a session `app up` opened and that
    ended with the tree unchanged) on the tree the report's Tree line names,
    which is the code being shipped once check-fresh.py has passed. Its latest
    RUNNING_SHOWN runs are shown; the files the last one left in the
    condition's evidence folder are listed with it (an empty one too: the
    command left it so). A problem is a condition
    the report says was exercised with no such observation, an output file
    that is gone or no longer ends as the transcript noted, or a listed file
    that is gone or elsewhere: the description is then not generated
    and not published, never written without the evidence. A condition the
    user chose to publish without its evidence (unverified) is not shown, and
    reads as not verified."""
    from . import app_run, recipe
    ad = Path(ad)
    try:
        rows = art.spec_eval(ad / "SPEC_EVAL.md")["rows"]
    except art.ArtifactError:
        return {}, [], []
    waived = unverified(state, ad)
    claimed, bad = [], []
    for row in rows:
        level = art.verified_level(row.get("Level", ""))
        if row["Verdict"].strip().lower() != "manual" and \
                level["level"] == art.RUNNING_LEVEL and not level["not_verified"] \
                and row["#"].strip() not in waived:
            claimed.append(row["#"].strip())
    if not claimed:
        return {}, [], []
    rec, no_recipe = recipe.usable(state, ad)
    tree = report_tree(ad)
    shown, problems = {}, []
    for cid in claimed:
        says = (f"condition {cid}: SPEC_EVAL.md says it was checked against the running "
                "system, but ")
        if rec is None:
            problems.append(f"{says}the run has no run recipe to run ({no_recipe})")
            bad.append(cid)
            continue
        if tree is None:
            problems.append(f"{says}its Tree line names no tree, so nothing says which "
                            "code was observed")
            bad.append(cid)
            continue
        entries, why = app_run.observations(ad, cid, rec, tree)
        if not entries:
            problems.append(f"{says}{why} ({app_run.path(ad, 'transcript')})")
            bad.append(cid)
            continue
        runs = []
        for entry in entries[-RUNNING_SHOWN:]:
            lines, wrong = app_run.output_lines(entry)
            files, lost = ([], []) if entry is not entries[-1] else \
                app_run.evidence_files(ad, entry)
            wrong = ([wrong] if wrong else []) + lost
            problems += [f"condition {cid}: its run against the running app cites "
                         f"evidence that is not there: {p}" for p in wrong]
            if wrong and cid not in bad:
                bad.append(cid)
            runs.append({"entry": entry, "lines": lines, "files": files})
        shown[cid] = runs
    return shown, problems, bad


def evidence_stamp(running):
    """What identifies the evidence a description was generated from: each
    shown run's output file and listed files, as [condition, path, SHA-256]."""
    stamp = []
    for cid, runs in (running or {}).items():
        for seen in runs:
            output = Path(str(seen["entry"].get("output") or ""))
            try:
                digest_ = hashlib.sha256(output.read_bytes()).hexdigest()
            except OSError:
                digest_ = ""
            stamp.append([cid, str(output), digest_])
            stamp += [[cid, f["path"], f["sha256"]] for f in seen["files"]]
    return sorted(stamp)


def evidence_problems(state, ad):
    """Why the running-system evidence is not what a description generated
    for this run cites (running_evidence's problems, or evidence that changed
    since generate() read it); [] when it is."""
    running, problems = running_evidence(state, ad)
    if problems:
        return problems
    if evidence_stamp(running) != (state.get("phase6", {}).get("evidence") or []):
        return [("the evidence from the running application is not what this "
                 "description was generated from (a run was added, or a file changed): "
                 "run `autodev.py next`, which generates the description again")]
    return []


def shown_words(text, command=False):
    """`text` (a command, or the expectation a worker wrote) as an inline code
    span: one line, each credential's value replaced, and the whole of it held
    back when it still looks like a secret after that. Nothing in it is live
    Markdown: a mention, a link, an HTML tag or a closing tag stays text."""
    text = " ".join(str(text or "").split())
    while True:  # a private key pasted on one line
        begin = KEY_BEGIN_RE.search(text)
        if not begin:
            break
        end = KEY_END_RE.search(text, begin.end())
        text = text[:begin.start()] + REDACTED + (text[end.end():].lstrip("-") if end else "")
    text = redact(text, command=command)
    return code(WITHHELD if looks_secret(text) else text)


def running_intro(seen, show_output=True):
    """The line that introduces one run against the running application: how
    it was exercised, what was expected (written down before it ran), what a
    file it left is, and its exit code. All of it from the transcript. With
    `show_output` false (`publish_app_output: false`), the command line is
    left out, as its output is."""
    entry = seen["entry"]
    via = str(entry.get("via") or "")
    expected = " ".join(str(entry.get("expected") or "").split()).rstrip(".")
    ran = f"ran {shown_words(entry.get('command', ''), command=True)}" if show_output \
        else "ran the recipe's command for that way"
    text = (f"Against the running application, through {WAYS.get(via, via)}, {ran}, "
            f"expecting {shown_words(expected or 'nothing stated')} (written down before "
            "it ran).")
    for file in seen["files"]:
        what = f"a screenshot ({file['image']})" if file["image"] else "a file"
        if not file["size"]:
            text += f" It left an empty file, {shown_words(file['name'])}."
            continue
        text += (f" It left {what}, {shown_words(file['name'])} ({file['size']:,} bytes, "
                 "SHA-256 "
                 f"`{file['sha256'][:16]}`), {NOT_ATTACHED}.")
    return text + f" It exited {entry.get('exit')}:"


def running_output(lines):
    """The last lines a run against the running application printed, each cut
    to RUNNING_WIDTH characters, without terminal colour codes, and with each
    credential's value replaced (cmd_ship.redact_lines: a private key's lines,
    and a line that still looks like a secret, are held back as one line that
    says so, never dropped without a word). A line is cut to a few times the
    width before it is redacted, at a space, so a long line costs no more
    than a short one and no part of a value is left at the cut."""
    from .app_run import TAIL as kept
    out = []
    for line in redact_lines([cut_line(ANSI_RE.sub("", ln).rstrip())
                              for ln in lines[-kept:]]):
        out.append(line if len(line) <= RUNNING_WIDTH else
                   line[:RUNNING_WIDTH - 1] + "…")
    while out and not out[-1].strip():
        out.pop()
    while out and not out[0].strip():
        out.pop(0)
    return out or ["(it printed nothing)"]


def cut_line(line, limit=4 * RUNNING_WIDTH):
    """`line` cut to `limit` characters before it is redacted: at the last
    space, so the cut never leaves the start of a value standing."""
    if len(line) <= limit:
        return line
    head = line[:limit]
    return (head.rsplit(None, 1)[0] if " " in head.strip() else "") + " …"


def parse_runs(path):
    """`Key: value` runs from a base-run or evidence file; Output keeps its lines."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    runs, current, key = [], None, None
    for line in text.splitlines():
        match = re.match(r"^(Expected|Commit|Command|Result|Output)(?: \(last lines\))?:"
                         r"\s*(.*)$", line)
        if match:
            key, value = match.group(1), match.group(2)
            if key in ("Expected", "Commit") or current is None or (
                    key == "Command" and "Command" in current):
                current = {}
                runs.append(current)
            current[key] = [] if key == "Output" else value.strip()
            if key == "Output" and value.strip():
                current[key].append(value)
            continue
        if current is not None and key == "Output":
            current["Output"].append(line.strip("\n"))
        elif current is not None and key and key != "Output" and line.startswith(" "):
            current[key] = (current[key] + " " + line.strip()).strip()
    for r in runs:
        if "Output" in r:
            while r["Output"] and not r["Output"][-1].strip():
                r["Output"].pop()
    return runs


def person_checks(manual, na_rows, ev, conditions):
    """The checks a person makes. What the coder and the acceptance tester
    wrote (the steps, why no check can drive it, the proxy run instead) is
    quoted: it may name a condition ID or a .auto-dev/ path. The checkbox stays
    outside the region, so ticking it on GitHub doesn't unquote the rest."""
    lines = []
    by_id = {c["id"]: c for c in conditions}
    for cond, row in manual:
        evidence = re.sub(r"^a human must check:\s*", "", row.get("Evidence", "").strip(),
                          flags=re.IGNORECASE)
        lines += [f"- [ ] **{cond['text']}** {QUOTE_OPEN}",
                  f"  1. {evidence or 'check it by hand'}", QUOTE_CLOSE, ""]
    for row in na_rows:
        rid = row.get("#", "").strip()
        if not rid.endswith("(Edge)"):
            continue
        cond = by_id.get(rid.split()[0])
        if cond and cond["edge"]:
            proxy = row.get("Proxy a verifier can run", "").strip()
            if proxy and proxy.lower() != "none":
                # A cell that marks its own code keeps its marks; wrapping it
                # would break them.
                ran = proxy if "`" in proxy else f"`{proxy}`"
            else:
                ran = "nothing could be, because no test can drive it"
            lines += [f"- [ ] **{cond['edge']}** {QUOTE_OPEN}",
                      f"  1. {row.get('Why no check can drive it', 'check it by hand')}",
                      "",
                      "  Already checked automatically: " + ran, QUOTE_CLOSE, ""]
    return lines


def quoted_lines(body, lines):
    """Lines that carry the coder's own words (its reasons, which may name a
    condition or finding ID), inside a quoted region. The marker gets its own
    line: on the heading above, it would hide the heading from the lint's
    strict-heading check."""
    if not lines:
        return
    body.text(QUOTE_OPEN)
    for line in lines:
        body.text(line)
    body.text(QUOTE_CLOSE)


def test_changes(ev, url, sha, cut, wt, changes=(), excused=()):
    """Changes to tests: each acceptance check file changed, removed or added
    during the build (`changes`, from the diff against the approved
    contract), with its reason and its changed lines (bounded), then the
    audit's findings, less those on such a file (`excused`)."""
    rows = [r for r in ev["integrity"] if r not in excused]
    if not rows and not changes:
        return [("No existing test was deleted, skipped or weakened, and every new test "
                "checks something.")]
    lines = []
    for change in changes:
        path = change.get("to") or change["path"]
        removed = change["kind"] in (contract.FILE_REMOVED, contract.FILE_MISSING)
        target = link(url, cut if removed else sha, path)
        # The same reasons, flag and lines the contract section shows.
        reasons = change.get("reasons") or []
        why = ("because " + contract.said(reasons) if reasons and not change.get("again")
               else contract.because(change)[len(" — "):])
        tests = ("a file of tests" if change.get("check", True)
                 else "a file written with the tests")
        what = {contract.FILE_CHANGED: f"{tests} written before the code, changed "
                                       "during the build",
                contract.FILE_REMOVED: f"{tests} written before the code, removed "
                                       "during the build",
                contract.FILE_MOVED: f"{tests} written before the code, moved here "
                                     f"from `{change['path']}` during the build",
                contract.FILE_MISSING: "a file of tests MANIFEST.md names, missing",
                contract.FILE_ADDED: f"{tests} added during the build"}[change["kind"]]
        lines.append(f"- [`{path}`]({target}): {what} — {why}")
        shown, hidden = contract.bounded(change)
        if shown:
            lines += ["", "  ```diff"] + [f"  {h}" for h in shown] + (
                [f"  … {hidden} more changed lines"] if hidden else []) + ["  ```", ""]
    for row in rows:
        loc = row.get("Location", "").strip("` ")
        path, _, line = loc.partition(":")
        old = line.startswith("-")
        target = link(url, cut if old else sha, path, line.lstrip("-") or None)
        what = row.get("Finding", "").replace("_", " ").lower()
        reason = row.get("Reason", "").strip()
        why = (f"because {reason}" if row.get("Judgment", "").strip().lower() == "justified"
               else f"not justified: {reason}")
        lines.append(f"- [`{path}`]({target}): {what} — {why}")
    return lines


def test_strength(ev, state):
    line = ev.get("mutation_line", "")
    if not st.mutation_cap(state) or "off" in line.split(":")[0]:
        return ["Not run: the check was off."]
    if line.lower().startswith("not run"):
        # The coder's own reason (a cold run too slow), unless it names
        # something the description may not.
        reason = re.split(r"[:—]", line, maxsplit=1)[-1].strip(" .") if \
            re.search(r"[:—]", line) else ""
        if reason and not re.search(r"\.auto-dev/|`|\b[CMS]\d+\b", reason):
            return [f"Not run: {reason}."]
        return ["Not run: the check could not run on this pass."]
    ran, caught = mutation_counts(ev)
    if not ran:
        return ["Not run: no change could be checked this way."]
    out = [f"We put {ran} small deliberate bugs into the changed code (for example, a",
           "comparison flipped or a boundary moved by one) and ran the tests against "
           f"each. They caught {caught}." + (" Every one was caught." if caught == ran
                                              else "")]
    for row in ev["survivors"]:
        judgment = row.get("Judgment", "")
        reason = judgment.split("—", 1)[-1].strip()
        if judgment.lower().startswith("equivalent"):
            kind = f"harmless: no input can tell the two apart, because {reason}"
        else:
            kind = f"not caught: {reason}"
        out.append(f"- `{row.get('Location', '').strip('` ')}`, "
                   f"{row.get('Change', '')}: {kind}")
    return out


def mutation_counts(ev):
    """(bugs the tests ran against, bugs they caught) from SPEC_EVAL.md's
    mutation line."""
    counts = {k: int(v) for v, k in re.findall(
        r"(\d+)\s+(killed|timeout|survived|invalid)", ev.get("mutation_line", ""))}
    caught = counts.get("killed", 0) + counts.get("timeout", 0)
    return caught + counts.get("survived", 0), caught


def quality_gate(body, ad, state):
    base_signed = overrides.base_same(state)
    for check in state["settings"].get("gate", []):
        path = ad / "lint" / check.get("report", "")
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        found = art.lint_report(path)
        # As the gate ran it: a command's <args> is for `run … -- <arg>`.
        command = cmd_run.with_args(check["command"], ())
        if found["status"] == "skipped":
            body.text(f"- `{command}`: not run before the push; CI runs it")
            continue
        status = "passed" if found["status"] == "pass" else "failed"
        if status == "failed" and check.get("report") in base_signed:
            status = f"failed ({overrides.base_label(state)})"
        ran = command
        if found["scope"].startswith(art.SCOPED_PREFIX) and found["command"]:
            ran = found["command"]  # its scoped form, on the change's tests
            body.text(f"- `{ran}`: {status} (the change's tests; CI runs the whole check)")
        else:
            body.text(f"- `{ran}`: {status}")
        start = body.quote()
        tail = art.find_section(text, "Output tail") or ""
        output = [ln for ln in tail.splitlines() if not ln.startswith("```")
                  and not ln.startswith("**Suppressions")]
        while output and not output[-1].strip():
            output.pop()
        while output and not output[0].strip():
            output.pop(0)
        # A check that walks the filesystem lists the git-ignored scratch files;
        # they are noise to a reader, so the gate's output leaves them out.
        scratch = [ln for ln in output if ARTIFACTS in ln]
        if scratch:
            output = [ln for ln in output if ARTIFACTS not in ln]
            output.append(f"({len(scratch)} line(s) about git-ignored pipeline files "
                          "left out)")
        if output:
            body.block(ran, [("Output:", output)])
        body.unquote(start)


def review_lines(ad, state, ready=True):
    out = []
    for name, label in (("CODE_REVIEW.md", "Code review"),
                        ("SECURITY_REVIEW.md", "Security review")):
        try:
            text = art.read(ad / name)
        except art.ArtifactError:
            out.append(f"- {label}: not run")
            continue
        head = art.header_line(text, "**Overall confidence")
        if name == "CODE_REVIEW.md":
            label += " (one reviewer)"
        level = re.search(r"Overall confidence:\s*([A-Za-z]+)", head)
        reason = head.split("—", 1)[-1].strip() if "—" in head else ""
        counts = re.search(r"Must-fix:\s*(\d+) open · (\d+) fixed", text)
        opened, fixed = (counts.groups() if counts else ("0", "0"))
        total = int(opened) + int(fixed)
        # The reviewers' words (the confidence reason, each open finding) are
        # quoted, as they wrote them: they may name a finding ID.
        problems = "problem" if total == 1 else "problems"
        lead = f"{reason}. " if reason else ""
        out += [f"- {label} — confidence {level.group(1) if level else 'unknown'}: "
                + QUOTE_OPEN,
                f"  {lead}{total} {problems} that had to be fixed: {fixed} fixed, {opened} open"]
        out += open_findings(text, ready)
        if name == "SECURITY_REVIEW.md":
            out += follow_ups(text, separate_pr(state))
        out.append(QUOTE_CLOSE)
    return out


def plain_words(text, fid):
    """The `In plain words:` line of finding `fid`'s own `### <id>` block, or None.

    The match stops at the next `##`/`###` heading and takes one line, so it
    never runs into another finding's block."""
    match = re.search(rf"^### {re.escape(fid)}\b(?:(?!^###? ).)*?^In plain words:[ \t]*"
                      r"([^\n]+)", text, re.MULTILINE | re.DOTALL)
    return match.group(1).strip() if match else None


def separate_pr(state):
    """The pre-existing security findings the user sent to a separate PR at the
    ready-for-review gate (`mark triage-<id> --value separate`); `*` stands for the ones the
    gate grouped under "Others"."""
    ids = set()
    for step, mark in (state.get("marks") or {}).items():
        if step.startswith("triage-") and (mark or {}).get("value") == "separate":
            fid = step[len("triage-"):]
            ids.add("*" if fid.lower() == "others" else fid)
    return ids


def sent_to_separate_pr(text, ids):
    """SECURITY_REVIEW.md's pre-existing findings the user sent to a separate PR."""
    from .cmd_review import for_the_user
    if not ids:
        return []
    try:
        pre = for_the_user(text)
    except art.ArtifactError:
        return []
    asked = pre if len(pre) <= 3 else pre[:2]  # the gate asked these one by one
    return [row for row in pre
            if row.get("ID", "").strip() in ids or ("*" in ids and row not in asked)]


def follow_ups(text, ids):
    """One line per pre-existing security finding sent to a separate PR."""
    lines = []
    for row in sent_to_separate_pr(text, ids):
        what = plain_words(text, row.get("ID", "").strip()) or row.get("Finding", "").strip()
        lines.append(f"  - Follow-up for a separate PR: {what} "
                     f"({row.get('Location', '').strip()}); it predates this change")
    return lines


def open_findings(text, ready=True):
    lines = []
    for _, rows in art.tables(art.find_section(text, "Must-fix") or
                              art.find_section(text, "Findings") or ""):
        for row in rows:
            if art.is_open(row.get("Status", "")) and (
                    "Verdict" not in row or art.cell_word(row["Verdict"]) == "must-fix"):
                fid = row.get("ID", "").strip()
                where = row.get("Location", "").strip()
                what = plain_words(text, fid) or row.get("Finding", "").strip()
                lines.append(f"  - Still open: {what} ({where}); " + (
                    "shipped at the user's call at the ready-for-review gate" if ready else
                    "the user decides at the ready-for-review gate whether it ships"))
    return lines


def cut_sha(ad, wt):
    try:
        text = art.read(ad / "SPEC_EVAL.md")
    except art.ArtifactError:
        text = ""
    match = re.search(r"cut from \(`([0-9a-f]{7,40})`\)", text)
    sha = match.group(1) if match else ""
    if sha:
        code, out, _ = git(wt, "rev-parse", sha, check=False)
        if code == 0:
            return out.strip()
    return sha or "HEAD"


def old_sha(ad, cut):
    for path in art.condition_files(ad / "acceptance" / "base-run"):
        runs = parse_runs(path)
        if runs and re.fullmatch(r"[0-9a-f]{7,64}", runs[0].get("Commit", "")):
            return runs[0]["Commit"]
    return cut


def test_line(wt, path, name):
    try:
        lines = Path(wt, path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    return next((i for i, ln in enumerate(lines, 1) if name and name in ln), None)


def repo_url(wt):
    code, out, _ = run(["gh", "repo", "view", "--json", "url"], cwd=wt, check=False)
    try:
        return json.loads(out)["url"] if code == 0 else ""
    except (ValueError, KeyError):
        return ""


def link(url, sha, path, line=None):
    if not url:
        return path
    return f"{url}/blob/{sha}/{path}" + (f"#L{line}" if line else "")


# ---------------------------------------------------------------- publishing

def load(args):
    try:
        return st.load(args.dir)
    except st.StateError as exc:
        raise Fail(str(exc), CANNOT_RUN, "ERROR") from None


def gh(wt, *args):
    code, out, err = run(["gh", *args], cwd=wt, check=False)
    if code == 127:
        raise Fail("gh is not installed", CANNOT_RUN, "ERROR")
    return code, out, err


def publish(args):
    state = load(args)
    try:
        return publish_body(args, state)
    except Fail as exc:
        if exc.code != CANNOT_RUN:  # could not run is not an attempt
            note_attempt(args, state, exc.token, [str(exc)])
        raise


def note_attempt(args, state, token, problems, own=False):
    """Record a refused publish, for `next`. `own`: every problem is in what
    the orchestrator wrote (the lint's wording checks), so `next` sends it back
    to the write step once; any other refusal stops."""
    state.setdefault("phase6", {})["publish_attempt"] = {
        "result": token.lower(), "problems": problems, "seq": st.seq(state),
        **({"own": True} if own else {})}
    st.save(args.dir, state)


def publish_body(args, state):
    from .cmd_ship import lint_parts
    p6 = state.setdefault("phase6", {})
    wt, ad = state["worktree"], Path(state["artifact_dir"])
    sha, body = p6.get("verified_sha"), p6.get("body") or {}
    if not sha or body.get("sha") != sha:
        raise Fail("no description generated for the verified commit: run "
                   "`autodev.py next`", CANNOT_RUN, "ERROR")
    path = Path(body["path"])
    generated = read_generated(state, path)
    text = splice_written(generated, ad, p6.get("slots"))
    pr = p6.get("pr") or existing_pr(wt, state["branch"])
    live = ""
    if pr:
        code, out, err = gh(wt, "pr", "view", str(pr), "--json", "body")
        if code != 0:
            raise Fail(f"gh pr view {pr} failed: {(err or out).strip()}", CANNOT_RUN, "ERROR")
        live = json.loads(out).get("body", "")
        text = merge_live(live, text)
    if WRITE_RE.search(text):
        slots = ad / WRITE_FILE
        mine = slots.read_text(encoding="utf-8").split(SLOTS_MARK, 1)[-1] \
            if slots.exists() else ""
        where = slots if WRITE_RE.search(mine) else path
        raise Fail(f"{where} still holds a `<!-- WRITE: ... -->` line: replace each one "
                   "(the summary, the Assumptions to check, a section or checklist the repo's PR "
                   "template adds) first", FAILED, "UNWRITTEN")
    # Only what the orchestrator wrote is held to the lint's wording checks:
    # not what generate() wrote, nor what the PR already shows.
    own = by_hand(text, generated, live)
    # The sections written since generate() fit it can take it over the limit:
    # cut the output it quotes, and trust the regions the cut rewrote.
    text, moved, digests, (trimmed, whole) = cut_output(text, sha, p6.get("quoted", []))
    p6["quoted"] = sorted(digests)
    # Once the PR has a description, its checklist is the live one: edits stand.
    form, wording = lint_parts(text, state, checklist=not live.strip(), own=own)
    problems = form + wording
    if problems:
        note_attempt(args, state, "PROBLEMS", problems, own=not form)
        emit(args.json, "PROBLEMS", f"{len(problems)} problem(s); nothing published",
             problem=problems)
        return FAILED
    title = None
    if not pr:
        title = (args.title or "").strip() or git(wt, "log", "-1", "--format=%s").strip()
        if re.fullmatch(r"<[^<>]*>", title):
            raise Fail(f"the PR title is still the placeholder {title}: write the title "
                       "in its place", FAILED, "UNWRITTEN")
    with tempfile.NamedTemporaryFile("w", suffix=".md", dir=str(ad), delete=False,
                                     encoding="utf-8") as fh:
        fh.write(text)
        final = fh.name
    try:
        if pr:
            code, out, err = gh(wt, "pr", "edit", str(pr), "--body-file", final)
        else:
            code, out, err = gh(wt, "pr", "create", "--draft", "--base",
                                state["repo"]["base"], "--head", state["branch"],
                                "--title", title, "--body-file", final)
            match = re.search(r"/pull/(\d+)", out)
            pr = match.group(1) if match else None
    finally:
        os.unlink(final)
    if code != 0 or not pr:
        gh_cannot_run(code, err + out, "gh pr create/edit")  # gh broken: not a refusal
        raise Fail(f"GitHub did not take the PR: {(err or out).strip()}", FAILED, "REFUSED")
    comment_id = output_comment(wt, ad, pr, p6.get("output_comment"), sha, moved)
    code, out, err = gh(wt, "pr", "view", str(pr), "--json", "number,url,body")
    try:
        live = json.loads(out) if code == 0 else None
    except ValueError:
        live = None
    if not isinstance(live, dict):
        raise Fail(f"PR #{pr} was published, but `gh pr view {pr}` could not read it back "
                   f"(exit {code}): {(err or out).strip()[-300:]}. Run `pr publish` again "
                   "once gh works; it updates the same PR.", CANNOT_RUN, "ERROR")
    if f"Checked at commit {sha}" not in live.get("body", ""):
        raise Fail(f"PR #{pr} does not name commit {sha} after publishing: read it with "
                   f"`gh pr view {pr}`", FAILED, "NOT-PUBLISHED")
    p6.update({"pr": int(pr), "pr_url": live.get("url", ""), "published_sha": sha,
               "output_comment": comment_id})
    p6["body"]["published_seq"] = st.seq(state)
    p6.pop("publish_attempt", None)
    st.add_note(state, f"PR #{pr} description published for {sha}")
    cut = ""
    if moved:
        cut = (f"{trimmed} output block(s) cut to their last {TAIL} lines, {whole} moved "
               "whole; the full output is in the comment")
        st.add_note(state, f"PR #{pr} description over {BODY_LIMIT} characters: {cut}")
    inline = ""
    if state["settings"].get("inline_comments") and not p6.get("inline") and \
            p6["body"].get("ready"):  # once the ready-for-review gate is answered
        p6["inline"] = post_findings(state, ad, pr, sha)
        inline = describe_inline(p6["inline"])
        st.add_note(state, f"review findings on PR #{pr}: {inline}")
    st.save(args.dir, state)
    emit(args.json, "PUBLISHED", f"PR #{pr}", url=live.get("url", ""), commit=sha,
         inline_comments=inline, output_cut=cut)
    return 0


def read_generated(state, path):
    """pr-body.md as generate() wrote it. Refused (EDITED, which `next` answers
    by generating it again) once it is no longer that text, or with no digest
    of it in state.json (a description generated before 6.0): the orchestrator
    writes only pr-write.md, and an edit of the script's own text is never
    published, linted or not. Could not run (exit 2) when it can't be read."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Fail(f"could not read the generated PR description {path}: {exc}. Run "
                   "`autodev.py next`, which generates it again", CANNOT_RUN,
                   "ERROR") from None
    if digest(text) != (state.get("phase6") or {}).get("generated"):
        raise Fail(f"{path} is not the description `next` generated (it was edited, or "
                   "generated by an older version): nothing was published. Run "
                   f"`autodev.py next`, which generates it again; write only in "
                   f"{Path(path).parent / WRITE_FILE}", FAILED, "EDITED")
    return text


def body_edited(state, path):
    """Whether the description generated last is not pr-body.md as it stands
    (read_generated would refuse it): `next` generates it again."""
    try:
        read_generated(state, path)
    except Fail:
        return True
    return False


def by_hand(text, generated, live=""):
    """(everywhere, inside the evidence block): the lines of `text`, the
    finished description, that are neither generate()'s (`generated`) nor the
    live description's (`live`, already on the PR), each joined by newlines:
    what the orchestrator wrote in pr-write.md, which the lint's wording
    checks read (cmd_ship.lint_body). A line counts as generated or live only
    where it lines up with that text, in order (difflib), so a generated line
    the orchestrator edited, or copied into a section of its own, is its own;
    a box ticked or unticked is no edit (a checklist item keeps its words)."""
    lines = text.split("\n")
    mine = [True] * len(lines)

    def boxes_open(part):
        return [BOX_MARK_RE.sub(r"\1[ ]", ln) for ln in part.split("\n")]
    shown = boxes_open(text)
    for other in (generated, live):
        if not other:
            continue
        matcher = difflib.SequenceMatcher(None, boxes_open(other), shown, autojunk=False)
        for match in matcher.get_matching_blocks():
            mine[match.b:match.b + match.size] = [False] * match.size
    found = EVIDENCE_RE.search(text)
    first = text.count("\n", 0, found.start()) if found else len(lines)
    last = text.count("\n", 0, found.end()) if found else -1
    return ("\n".join(ln for ln, m in zip(lines, mine) if m),
            "\n".join(ln for i, (ln, m) in enumerate(zip(lines, mine))
                      if m and first <= i <= last))


# ---------------------------------------------------------------- inline findings

def post_findings(state, ad, pr, sha):
    """Post the review findings still open or advisory on the PR, once.

    Each goes inline at its `path:line` when that line is in the PR's diff
    (GitHub refuses any other line); the rest go in one general comment.
    A failure is reported, never fatal: the findings are still on disk.
    """
    wt = state["worktree"]
    # Each text is cleaned on its own: the review payload is one JSON line, so
    # cleaning it whole would blank every comment for one secret-looking line.
    findings = [dict(f, text=text) for f in review_findings(ad, state)
                if (text := clean(f["text"], wt).strip())]
    if not findings:
        return {"sha": sha, "inline": 0, "general": 0, "error": ""}
    in_diff = diff_lines(wt, state["repo"]["base"], sha)
    inline = [f for f in findings if f["line"] and f["line"] in in_diff.get(f["path"], ())]
    general = [f for f in findings if f not in inline]
    error = ""
    if inline:
        payload = {"commit_id": sha, "event": "COMMENT",
                   "body": "Findings from the automated code and security review that "
                           f"were not fixed in this PR, for reference.\n\n{MARKER}",
                   "comments": [{"path": f["path"], "line": f["line"], "side": "RIGHT",
                                 "body": f"{f['text']}\n\n{MARKER}"} for f in inline]}
        code, out, err = gh_with_file(wt, json.dumps(payload), "api", "--method", "POST",
                                      f"repos/{{owner}}/{{repo}}/pulls/{pr}/reviews",
                                      "--input", raw=True)
        if code != 0:
            error = f"inline review comments: {(err or out).strip()[:200]}"
            general, inline = findings, []
    if general:
        lines = [("Findings from the automated code and security review that were not "
                  "fixed in this PR, outside its diff:"), ""]
        lines += [f"- `{f['where']}`: {f['text']}" for f in general] + ["", MARKER]
        code, out, err = gh_with_file(wt, "\n".join(lines) + "\n", "pr", "comment",
                                      str(pr), "--body-file")
        if code != 0:
            error = (error + "; " if error else "") + \
                f"general comment: {(err or out).strip()[:200]}"
            general = []
    return {"sha": sha, "inline": len(inline), "general": len(general), "error": error}


def describe_inline(result):
    text = f"{result['inline']} posted inline, {result['general']} in a general comment"
    return text + (f"; failed: {result['error']}" if result["error"] else "")


def gh_with_file(wt, text, *args, raw=False):
    """Run gh with `text` in a file, its path last; `raw`: text already cleaned."""
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                     encoding="utf-8") as fh:
        fh.write(text if raw else clean(text, wt))
        name = fh.name
    try:
        return gh(wt, *args, name)
    finally:
        os.unlink(name)


def review_findings(ad, state):
    """[{path, line, where, text}] for each finding to post: open must-fix and
    advisory ones from both reviews, and a pre-existing security finding only
    when the user sent it to a separate PR at the gate."""
    found = []
    code = _read(ad / "CODE_REVIEW.md")
    for section, label in (("Must-fix", "Must-fix, left open at the ready-for-review gate"),
                           ("Advisory", "Advisory")):
        for _, rows in art.tables(art.find_section(code, section) or ""):
            for row in rows:
                if section == "Must-fix" and not row.get("Status", "").strip().lower(
                        ).startswith("open"):
                    continue
                found.append(finding(code, row, label))
    sec = _read(ad / "SECURITY_REVIEW.md")
    for _, rows in art.tables(art.find_section(sec, "Findings") or ""):
        for row in rows:
            verdict = row.get("Verdict", "").strip().lower()
            if verdict == "must-fix" and row.get("Status", "").strip().lower().startswith(
                    "open"):
                found.append(finding(sec, row, "Security must-fix, left open at the "
                                     "ready-for-review gate"))
            elif verdict == "advisory":
                found.append(finding(sec, row, "Security advisory"))
    found += [finding(sec, row, "Pre-existing security finding, left for a separate PR")
              for row in sent_to_separate_pr(sec, separate_pr(state))]
    return found


def finding(text, row, label):
    fid = row.get("ID", "").strip()
    what = (plain_words(text, fid) if fid else None) or row.get("Finding", "").strip()
    where = row.get("Location", "").strip().strip("`")
    path, _, rest = where.rpartition(":")
    number = re.match(r"\d+", rest)
    confidence = row.get("Confidence", "").strip()
    return {"path": path if number else where, "line": int(number.group(0)) if number
            else None, "where": where,
            "text": f"**{label}**" + (f" (confidence {confidence})" if confidence else "")
                    + f": {what}"}


def diff_lines(wt, base, sha):
    """{path: set of new-side line numbers} the PR's diff shows (hunks with context)."""
    code, merge_base, _ = git(wt, "merge-base", f"origin/{base}", sha, check=False)
    if code != 0:
        return {}
    # Fixed prefixes and no colour: the user's git config must not change what
    # is parsed (diff.noprefix, color.diff=always, an external diff tool).
    code, out, _ = git(wt, "-c", "core.quotePath=false", "diff", "--no-color",
                       "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", "-U3",
                       merge_base.strip(), sha, check=False)
    lines, path = {}, None
    for line in out.splitlines() if code == 0 else []:
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        match = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
        if match and path:
            start, count = int(match.group(1)), int(match.group(2) or 1)
            lines.setdefault(path, set()).update(range(start, start + count))
    return lines


def _read(path):
    try:
        return art.read(path)
    except art.ArtifactError:
        return ""


def existing_pr(wt, branch):
    code, out, _ = gh(wt, "pr", "list", "--head", branch, "--state", "open", "--json",
                      "number")
    try:
        found = json.loads(out) if code == 0 else []
    except ValueError:
        found = []
    return found[0]["number"] if found else None


# The sections a description written before 5.3 held the evidence in, at the
# top level: merge_live swaps them for the evidence block.
LEGACY = ("Acceptance conditions", "Quality gate", "Review", "Overrides by the user")
# What a template's testing section held before 5.3: dropped on a refresh.
LEGACY_POINTER = "See _Acceptance conditions_ and _Quality gate_ above."


def merge_live(live, new):
    """The live description with its evidence block replaced from `new`'s:
    everything else stands, the sections written by hand and any edit made on
    GitHub. A box a person ticked under Checks for a person stays ticked, and
    the Assumptions to check, once written, are kept. A live description from
    before 5.3 (no evidence block, the evidence in top-level sections) has
    those sections replaced by `new`'s evidence section, where the first of
    them was, its Assumptions moved into the block."""
    if not live.strip():
        return new
    fresh = EVIDENCE_RE.search(new)
    if fresh is None:
        return close_text(live)
    block = fresh.group(0)
    old = EVIDENCE_RE.search(live)
    if old is not None:
        block = carry(old.group(0), block)
        return close_text(live[:old.start()] + block + live[old.end():])
    # Before 5.3: the evidence was in top-level sections of its own.
    heading = new[:fresh.start()].rstrip("\n").rsplit("\n", 1)[-1]
    out, placed, assumptions, ticked = [], False, None, set()
    for head, body in split_sections(live, top=True):
        name = head[3:].strip() if head else ""
        if name == "Acceptance conditions":  # a person's ticks under its checks
            ticked = set(re.findall(r"^- \[x\] \*\*(.+?)\*\*", body, re.MULTILINE))
        if head and (norm(name) == norm(heading[3:]) or body.strip() == LEGACY_POINTER):
            continue  # 5.2's testing section, which pointed at the evidence
        if name in LEGACY:
            if not placed:
                out.append((heading, block + "\n"))
                placed = True
            continue
        if name == "Assumptions" and not WRITE_RE.search(body):
            assumptions = body
            continue
        out.append((head, body))
    if not placed:
        out.append((heading, block + "\n"))
    text = "\n".join((f"{h}\n" if h else "") + (keep_ticks(b, ticked) if h == heading else b)
                     for h, b in out)
    if assumptions is not None:
        text = replace_part(text, H_ASSUMPTIONS, assumptions.strip("\n"))
    return close_text(text)


def carry(live_block, block):
    """`block`, the new evidence block, with what a person did to the live one:
    the boxes ticked under Checks for a person, and the Assumptions to check
    once written."""
    ticked = set(re.findall(r"^- \[x\] \*\*(.+?)\*\*", evidence_part(live_block, H_ACCEPTANCE),
                            re.MULTILINE))
    block = keep_ticks(block, ticked)
    written = evidence_part(live_block, H_ASSUMPTIONS)
    if written.strip() and not WRITE_RE.search(written):
        block = replace_part(block, H_ASSUMPTIONS, written.strip("\n"))
    return block


def close_text(text):
    """The attribution and the marker close the description, whatever moved."""
    kept = [ln for ln in text.split("\n") if ln.strip() not in (ATTRIBUTION, MARKER)]
    return "\n".join(kept).rstrip() + f"\n\n{ATTRIBUTION}\n{MARKER}\n"


HEADING_LINE_RE = re.compile(r"^#{1,6} ")
FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def split_sections(text, top=False):
    """[(heading line or '', body)] split at each heading line (`#` to
    `######`) and the evidence block's closing line (so the Assumptions to
    check end there), outside code fences; with `top`, at `## ` headings only.
    Joined back with "\n".join(f"{h}\n" + b), the parts give the text again
    when no heading is followed at once by another."""
    parts, heading, body, fence = [], "", [], None
    for line in text.split("\n"):
        mark = FENCE_OPEN_RE.match(line)
        if fence is None and mark:
            fence = mark.group(1)
        elif fence is not None and mark and mark.group(1)[0] == fence[0] and \
                len(mark.group(1)) >= len(fence) and not mark.group(2).strip():
            fence = None
        elif fence is None and (line.startswith("## ") if top else (
                HEADING_LINE_RE.match(line) or line.strip() in (EVIDENCE_CLOSE, PREAMBLE))):
            parts.append((heading, "\n".join(body)))
            heading, body = line.rstrip(), []
            continue
        body.append(line)
    parts.append((heading, "\n".join(body)))
    return [(h, b) for h, b in parts if h or b.strip()]


def _part_re(heading):
    level = len(heading) - len(heading.lstrip("#"))
    return re.compile(rf"^{re.escape(heading)}[ \t]*\n(.*?)(?=^#{{1,{level}}} |"
                      rf"^{re.escape(EVIDENCE_CLOSE)}|\Z)", re.MULTILINE | re.DOTALL)


def evidence_part(text, heading):
    """What the evidence block holds under `heading` (H_ACCEPTANCE, …), up to
    the next heading of its level or above, or the block's end: '' without it."""
    block = EVIDENCE_RE.search(text)
    found = _part_re(heading).search(block.group(0)) if block else None
    return found.group(1) if found else ""


def replace_part(text, heading, body):
    """`text` with what its evidence block holds under `heading` replaced by
    `body` (followed by one blank line)."""
    block = EVIDENCE_RE.search(text)
    if block is None:
        return text
    inner = _part_re(heading).sub(lambda m: m.group(0)[:m.start(1) - m.start(0)]
                                  + body + "\n\n", block.group(0), count=1)
    return text[:block.start()] + inner + text[block.end():]


def keep_ticks(body, ticked):
    """A person's ticked box under Checks for a person stays ticked."""
    head, sep, rest = body.partition(H_PERSON)
    for title in ticked:
        rest = rest.replace(f"- [ ] **{title}**", f"- [x] **{title}**")
    return head + sep + rest


def guidance_paths(settings, wt):
    """The written rules for PRs the profile names (`pr_guidance`) that are
    there: a path in the repo (one that leads out of it is left out), or one
    on this machine, absolute or under `~`, which only a confirmed profile
    may name (validate-config refuses it in .auto-dev.yml). Shown as the
    profile writes them."""
    found = []
    for path in (settings or {}).get("pr_guidance") or []:
        path = str(path).strip()
        full = Path(os.path.expanduser(path))
        if path and not full.is_absolute():
            if not wt:
                continue
            root = Path(wt).resolve()
            full = (root / full).resolve()
            try:  # a repo path stays in the repo
                full.relative_to(root)
            except ValueError:
                continue
        if path and full.is_file():
            found.append(path)
    return found


def output_comment(wt, ad, pr, comment_id, sha, moved=()):
    """Post or edit the PR's one output comment: what generate() moved there
    and the output `moved` (cut_output's) cut from the description; marked
    superseded once there is none. Returns its id."""
    path = ad / "pr-output-comment.md"
    body = comment_text(ad, sha, moved)
    if body is None:
        if not path.exists() and not comment_id:
            return None
        if not path.exists():
            body = (f"{COMMENT_HEAD} {sha[:12]}: superseded, the PR description holds "
                    f"this commit's output.\n\n{MARKER}\n")
        else:
            body = path.read_text(encoding="utf-8")
    if not comment_id:
        comment_id = find_comment(wt, pr)
    with tempfile.NamedTemporaryFile("w", suffix=".md", dir=str(ad), delete=False,
                                     encoding="utf-8") as fh:
        fh.write(body)
        name = fh.name
    try:
        if comment_id:
            code, out, err = gh(wt, "api", "-X", "PATCH",
                                f"repos/{{owner}}/{{repo}}/issues/comments/{comment_id}",
                                "-F", f"body=@{name}")
        else:
            code, out, err = gh(wt, "pr", "comment", str(pr), "--body-file", name)
            match = re.search(r"issuecomment-(\d+)", out)
            comment_id = match.group(1) if match else None
    finally:
        os.unlink(name)
    if code != 0:
        gh_cannot_run(code, err + out, "the output comment")
        raise Fail(f"could not write the output comment: {(err or out).strip()}", FAILED,
                   "REFUSED")
    return comment_id


def find_comment(wt, pr):
    code, out, _ = gh(wt, "pr", "view", str(pr), "--json", "comments")
    try:
        comments = json.loads(out).get("comments", []) if code == 0 else []
    except ValueError:
        comments = []
    for comment in comments:
        if comment.get("body", "").startswith(COMMENT_HEAD):
            match = re.search(r"(\d+)$", comment.get("url", ""))
            if match:
                return match.group(1)
    return None


def main(args):
    return publish(args)
