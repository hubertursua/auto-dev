"""How a gate's summary is laid out for the person answering it, and the codes
it gives what it lists.

Every gate summary (post-plan, pr, ready, main) has the same blocks, in this
order, so the user always knows where to look:

    <the header: what the gate is about>
    Needs your decision (n):           D1, D2, … one sentence each
    Not checked in the running app (n): N1, N2, … (gates after the build)
    Checks:                            one line each; green collapses to one line
    Details: <where to read more>

A code a summary shows always comes with its name or a few words of what it
is: `P3 "<the condition's words>"`, `C1 "<the finding's title>"`. The D and N
codes are numbered afresh each time a gate is asked; `next` saves them in
state.json (gate_codes), and `autodev.py gate … --reason` writes each code the
user's answer names out in full (expand), so the worker that acts on their
words never has to guess what `D2` was.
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
# `C1.ts`, `C1-ish`), though a range (`D1-D3`) names both ends.
CODE_RE = re.compile(r"(?<![\w/.-])(" + codes.pattern(("P", "PS", "B", "C", "S", DECIDE,
                                                      UNCHECKED))
                     + r")(?!\w|\.\w|-[a-z])")


def has_name(text, end):
    """Whether the code ending at `end` in `text` already has its name beside
    it: ` (…)`, `(…)` or ` "…"`."""
    return text[end:].startswith((" (", "(", ' "'))


def short(text, limit=NAME_MAX):
    """`text` on one line, cut at a word boundary with `…` past `limit`."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return (cut or text[:limit]).rstrip(",;:—- ") + "…"


def named(code, names):
    """`code` with its name beside it: `P3 "the list shows the due date"`, or the
    code alone when the run has no name for it."""
    name = names.get(code)
    return f'{code} "{short(name)}"' if name else code


class View:
    """One gate summary: the blocks above, filled in by a gate's builder."""

    def __init__(self):
        self.header, self.decisions, self.unchecked = [], [], []
        self.checks, self.notes, self.details = [], [], []
        self.questions = []  # extra AskUserQuestion questions (the triage ones)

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
            out += [f"  {DECIDE}{i}  {t}" for i, t in enumerate(self.decisions, 1)]
        else:
            out.append("Needs your decision: nothing")
        if after_build:
            if self.unchecked:
                out.append(f"Not checked in the running app ({len(self.unchecked)}):")
                out += [f"  {UNCHECKED}{i}  {t}" for i, t in enumerate(self.unchecked, 1)]
            else:
                out.append("Not checked in the running app: nothing")
        if self.checks:
            out.append("Checks:")
            out += [f"  {line}" for line in self.checks]
        out += self.notes
        if self.details:
            out.append("Details: " + " · ".join(self.details))
        if self.decisions or self.unchecked:
            out.append("When you answer, name an item by its code (D2, P3): the run "
                       "reads it as the item.")
        return out


def label(text, known):
    """`text` with a name beside each code it holds that the run can name
    (`must-fix decided 2-1: C1` → `… C1 "null due date crashes sort"`)."""
    def one(match):
        code = match.group(1)
        return code if has_name(text, match.end()) else named(code, known)
    return CODE_RE.sub(one, text or "")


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
    """The codes `lines` hold."""
    return {m.group(1) for line in lines for m in CODE_RE.finditer(line)}


def gate_names(ad, state, gate):
    """{code: name} for the codes the user may name answering `gate`: only the
    ones its last summary showed (gate_codes, which `next` saves), so a word
    that looks like a code ("an S3 bucket") is left alone, and none at all for
    a gate that summary was not for."""
    saved = (state or {}).get("gate_codes") or {}
    if saved.get("gate") != gate:
        return {}
    allowed = set(saved.get("shown") or [])
    out = {c: n for c, n in names(ad, state).items() if c in allowed}
    out.update(saved.get("codes") or {})
    return out


def stop_names(ad, state):
    """{code: name} for the codes the stop the user answers showed (its report
    lines): a stop has no D or N items."""
    stop = (state or {}).get("stop") or {}
    allowed = shown(list(stop.get("report") or []) + [str(stop.get("rule") or "")])
    return {c: n for c, n in names(ad, state).items() if c in allowed}


def expand(text, known):
    """`text` with each code it names written out: `D2` → `D2 (<its text>)`,
    once per code, and never inside a code already followed by its name."""
    seen = set()

    def one(match):
        code = match.group(1)
        if code in seen or code not in known or has_name(text, match.end()):
            return code
        seen.add(code)
        return f"{code} ({short(known[code], 300)})"

    return CODE_RE.sub(one, text or "")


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
