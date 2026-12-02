"""How a gate's summary is laid out for the person answering it, and the key
to the codes it and a stop's report use.

Every gate summary (post-plan, pr, ready, main) has the same blocks, in this
order, so the user always knows where to look:

    <the header: what the gate is about>
    Needs your decision (n):           D1, D2, … one sentence each
    Not checked in the running app (n): N1, N2, … (gates after the build)
    Checks:                            one line each; green collapses to one line
    Details: <where to read more>
    Codes in this summary:             each other code the lines use, and what it is

Codes stay short in the lines; the key at the end says what each one is (a
condition's words, a finding's title), so the user never looks one up. `next`
adds the same key to a stop's report. D and N need none: each is its own
line. When the user's answer names codes, their words are kept as they typed
them, and the worker that acts on them gets the same kind of key beside them
(key_text): `next` saves what the gate's D and N items were (state.json
gate_codes), since nothing else records them.
"""

import re

from . import artifacts as art
from . import codes

# The longest a name may get beside its code before it is cut, in characters.
NAME_MAX = 120
DECIDE, UNCHECKED = "D", "N"
# The codes a user's answer may name (lib/codes.py): the conditions, the plan
# critic's blockers, the findings, and the gate's own D and N items.
# A code stands alone: not inside a word, a path or a file name (`P2P`,
# `C1.ts`, `C1-ish`); in a range (`D1-D3`) only the first end counts. What the user
# sees writes it with a `#` (`#C1`, TAG); the run's files and the scripts keep
# it bare, and the user may type it either way.
TAG = "#"
CODE_RE = re.compile(r"(?<![\w/.#-])(#?" + codes.pattern(("P", "PS", "B", "C", "S",
                                                         DECIDE, UNCHECKED))
                     + r")(?!\w|\.\w|-[a-z])")


def bare(code):
    """A code as the run keeps it: `#c1` → `C1`."""
    return code.lstrip(TAG).upper()


def tag(text, known):
    """`text` as the user sees it: each code `known` holds (the run's conditions,
    findings and blockers, a gate's D and N items) written with its `#`
    (`C1` → `#C1`). Text in backticks (a command, a path, a test name) is left
    as it is: a `#` there would change what it says."""
    parts = str(text).split("`")
    for i in range(0, len(parts), 2):  # outside backticks only
        parts[i] = CODE_RE.sub(lambda m: TAG + bare(m.group(1))
                               if bare(m.group(1)) in known else m.group(1), parts[i])
    return "`".join(parts)


def short(text, limit=NAME_MAX):
    """`text` on one line, cut at a word boundary with `…` past `limit`."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return (cut or text[:limit]).rstrip(",;:—- ") + "…"


class View:
    """One gate summary: the blocks above, filled in by a gate's builder."""

    def __init__(self):
        self.header, self.decisions, self.unchecked = [], [], []
        self.checks, self.notes, self.details = [], [], []
        self.questions = []  # extra AskUserQuestion questions (the triage ones)
        self.defined = set()  # codes the header lists with their words (the plan's)
        self.known = {}  # {code: what it is}, for the key at the end
        self.hint = True  # the line on naming items by code: the run's first gate only

    def decide(self, text):
        """An item the user decides on: D<n>. Returns its code."""
        self.decisions.append(text)
        return f"{DECIDE}{len(self.decisions)}"

    def not_checked(self, text):
        """A condition not checked against the running app: N<n>."""
        self.unchecked.append(text)
        return f"{UNCHECKED}{len(self.unchecked)}"

    def codes(self):
        """{code: its text} for the D and N items, as numbered in lines()."""
        out = {f"{DECIDE}{i}": t for i, t in enumerate(self.decisions, 1)}
        out.update({f"{UNCHECKED}{i}": t for i, t in enumerate(self.unchecked, 1)})
        return out

    def lines(self, after_build=True):
        out = list(self.header)
        if self.decisions:
            out.append(f"Needs your decision ({len(self.decisions)}):")
            out += [f"  {TAG}{DECIDE}{i}  {t}" for i, t in enumerate(self.decisions, 1)]
        else:
            out.append("Needs your decision: nothing")
        if after_build:
            if self.unchecked:
                out.append(f"Not checked in the running app ({len(self.unchecked)}):")
                out += [f"  {TAG}{UNCHECKED}{i}  {t}"
                        for i, t in enumerate(self.unchecked, 1)]
            else:
                out.append("Not checked in the running app: nothing")
        if self.checks:
            out.append("Checks:")
            out += [f"  {line}" for line in self.checks]
        out += self.notes
        if self.details:
            out.append("Details: " + " · ".join(self.details))
        out += key_lines(out, self.known, skip=self.defined)
        if self.hint and (self.decisions or self.unchecked):
            out.append("When you answer, you can name an item by its code (#D2, #P3).")
        return [tag(line, self.known) for line in out]


def first_gate(state):
    """Whether no decision gate (post-plan, pr, ready, main) was answered yet in
    this run: the line on naming items by code is shown then only."""
    return not any(g.get("gate") in ("post-plan", "pr", "ready", "main")
                   for g in (state or {}).get("gates") or [])


# ---------------------------------------------------------------- names

def plan_names(ad):
    """{P1/PS1: the condition's words} from PLAN.md; {} when it can't be read."""
    try:
        return {c["id"]: c["text"] for c in art.spec_conditions(ad / "PLAN.md")}
    except (art.ArtifactError, OSError):
        return {}


def finding_names(ad):
    """{C1/S1: the finding's title} from CODE_REVIEW.md and SECURITY_REVIEW.md."""
    out = {}
    for name in ("CODE_REVIEW.md", "SECURITY_REVIEW.md"):
        try:
            text = art.read(ad / name)
        except (art.ArtifactError, OSError):
            continue
        for _, rows in art.tables(text):
            for row in rows:
                rid, finding = row.get("ID", "").strip(), row.get("Finding", "").strip()
                if re.fullmatch(r"[CS]\d+", rid) and finding:
                    out.setdefault(rid, finding)
    return out


def blocker_names(ad, state):
    """{B1: the blocker} from the plan review whose blockers are open, or the
    latest one."""
    folder = ad / "plan-review"
    n = (state or {}).get("plan_blockers")
    paths = [folder / f"{n}.md"] if n is not None else sorted(
        folder.glob("*.md"), key=lambda p: (len(p.stem), p.stem)) if folder.is_dir() else []
    for path in reversed(paths):
        try:
            return {b["id"]: b["text"] for b in art.plan_review(path)["blockers"]}
        except (art.ArtifactError, OSError):
            continue
    return {}


def names(ad, state):
    """{code: name} for every condition, finding and plan-critic blocker the
    run has."""
    return {**plan_names(ad), **finding_names(ad), **blocker_names(ad, state)}


def shown(lines):
    """The codes `lines` hold, bare."""
    return {bare(m.group(1)) for line in lines for m in CODE_RE.finditer(str(line))}


def gate_names(ad, state, gate):
    """({code: name} the user may name answering `gate`, {the codes its last
    summary showed}): the run's conditions, findings and blockers, and that
    summary's D and N items (gate_codes, which `next` saves; none for a gate
    that summary was not for)."""
    saved = (state or {}).get("gate_codes") or {}
    if saved.get("gate") != gate:
        return names(ad, state), set()
    return ({**names(ad, state), **(saved.get("codes") or {})},
            set(saved.get("shown") or []) | set(saved.get("codes") or {}))


def stop_names(ad, state):
    """({code: name} the user may name answering a stop, {the codes its report
    showed}): a stop has no D or N items."""
    stop = (state or {}).get("stop") or {}
    return names(ad, state), shown(list(stop.get("report") or [])
                                   + [str(stop.get("rule") or "")])


def answer_key(text, known_shown):
    """{code: what it is} for the codes the user's `text` names: one written
    with its `#` (`#C4`) whatever the run can name; one written without it
    (`C4`, as people often type) only when the summary or report they answer
    showed it, so a word that merely looks like one (a priority `P1`, an `S3`
    bucket) gets no key line."""
    known, shown_codes = known_shown
    out = {}
    for match in CODE_RE.finditer(text or ""):
        code = bare(match.group(1))
        tagged = match.group(1).startswith(TAG)
        if code in known and code not in out and (tagged or code in shown_codes):
            out[code] = known[code]
    return out


def used(text, known):
    """{code: what it is} for each code in `text` that `known` names, in the
    order the text first uses them."""
    out = {}
    for match in CODE_RE.finditer(text or ""):
        code = bare(match.group(1))
        if code in known and code not in out:
            out[code] = known[code]
    return out


def key_lines(lines, known, head="Codes in this summary:", skip=()):
    """The key to the codes `lines` use: a heading, then one `  <code>  <what it
    is>` line each, leaving out `skip` (codes the lines define themselves);
    [] when they use none."""
    found = {c: n for c, n in used("\n".join(lines), known).items() if c not in skip}
    if not found:
        return []
    return [head] + [f"  {TAG}{code}  {short(name)}" for code, name in found.items()]


def key_text(words, key):
    """The user's `words` as they typed them, with the key to the codes they
    name below them, for a worker that never saw the summary."""
    if not key:
        return words
    ordered = {**used(words, key), **key}  # in the order the words name them
    return (words + "\nCodes in the user's words: "
            + "; ".join(f"{TAG}{code} = {short(name, 300)}"
                        for code, name in ordered.items()))


# ---------------------------------------------------------------- the plan

def plan_facts(ad):
    """What the post-plan gate shows from PLAN.md: {assumptions: [..], size,
    files: [..], migrations, risk_why}. Missing parts are empty."""
    try:
        text = art.read(ad / "PLAN.md")
    except (art.ArtifactError, OSError):
        return {"assumptions": [], "size": "", "files": [], "migrations": "",
                "risk_why": ""}

    def bullets(name):
        body = art.find_section(text, name) or ""
        items, current = [], None
        for line in body.splitlines():
            if re.match(r"^\s{0,1}[-*]\s+\S", line):
                current = line.strip()[2:].strip()
                items.append(current)
            elif current is not None and line.strip() and line[:1] in " \t":
                items[-1] += " " + line.strip()
            elif not line.strip():
                current = None
        return [i for i in items if not i.startswith("<")
                and not re.match(r"none\b", i.strip("`*_ ").lower())]

    def prose(name):
        body = art.find_section(text, name) or ""
        return " ".join(ln.strip() for ln in body.splitlines()
                        if ln.strip() and not ln.strip().startswith(("-", "*", "<")))

    risk_why = ""
    for line in text.splitlines():
        if art.RISK_RE.match(line):
            risk_why = re.split(r"\s[—–-]\s", line, maxsplit=1)[1].strip() \
                if re.search(r"\s[—–-]\s", line) else ""
            break
    return {"assumptions": bullets("Assumptions"), "size": prose("Size check"),
            "files": bullets("Files"), "migrations": prose("Migrations"),
            "risk_why": risk_why}
