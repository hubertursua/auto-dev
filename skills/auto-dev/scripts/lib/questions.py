"""The questions on the contract a run carries to the ready-for-review gate
instead of stopping for them (6.0): the planner's chosen reading of a
condition that reads two ways, and a spec problem the reviewer raised that
the build can go on around. The coder's own changes to the checks and the
conditions are the contract's diff (lib/contract.py) and come first at the
gate; these come right after them, before every other decision.

`next` records each one in state.json's `questions` when it reads the result
that raises it, and the gates read them back:

  reading  {key: reading:<id>, kind, id, tested, other, tester, tester_seq,
           seq, earlier}: the readings acceptance/AMBIGUOUS.md gave when the
           acceptance tester (job `tester`) returned the condition as
           ambiguous (a later tester's replaces them; `earlier` keeps the
           ones replaced). The planner's decision is read from the log: the
           first planner revision after that tester whose brief named the
           condition, its `reading` `tester` or `other`. None after it means
           the planner's decisions in a row ran out (cmd_next.PLAN_DECISIONS):
           the checks' reading stands, though PLAN.md's Assumptions may record
           the planner's last choice, so the coder is told to build to the
           checks (`checks_reading`, checks_text).
  spec     {key: spec:<worker>-<n>:<id>, kind, id (`missing` for a criterion
           the plan lacks), why, job, block, seq}: one line of the reviewer's
           spec-problems file that isn't marked blocking (a blocking one stops
           the run, stop 20), with the condition's PLAN.md block as it stood.

Its status, from the run's own records:
  dropped   the result that raised it was set aside (a retry at a stop), or a
            later one on the same condition (the same missing criterion)
            replaces it while it is still open: never shown. A settled one
            stays listed with its outcome, and the later one says what it was
            ("previously kept …")
  changed   the condition changed since: its PLAN.md block differs from the
            sealed copy's (a reading, whose Assumptions lines naming it count
            too) or from the block when it was raised (a spec problem). The
            contract's diff shows that change, with its reasons; the question
            is settled by it
  answered  the user named it (its D code) in a Fix these first answer that
            the fixer carried out
  kept      the user marked the PR ready with it on the gate: going on keeps
            the planner's reading, or PLAN.md as written. `questions_seen`
            ({key: digest}) holds the open ones the ready-for-review gate
            showed when it was last asked; `gate ready proceed` adds them to
            `questions_kept`, which a later ask (a commit before the PR is
            marked ready) never drops
  open      none of these: the ready-for-review gate asks it; the main gate
            asks one raised since

No question costs a round. Answering one with Fix these first runs the fixer
at no round, then the quality gate, a commit and a review pass, as any fix
named at that gate does.
"""

import hashlib
import json
import re

from . import artifacts as art
from . import contract
from .output import CANNOT_RUN, Fail

READING, SPEC = "reading", "spec"
MISSING = "missing"
# One line of acceptance/AMBIGUOUS.md: `<id>. <the reading tested> | <the other>`.
READING_RE = re.compile(r"^\s*[-*]?\s*(?:condition\s+)?(" + art.CONDITION_ID_PATTERN
                        + r")\s*[.:)|]\s*(.*)$", re.IGNORECASE)
WIDTH = 300  # characters of a reading or a why a gate line shows


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def short(text, limit=WIDTH):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


# ---------------------------------------------------------------- recording

def readings_in(path):
    """{condition id: (the reading tested, the other)} from AMBIGUOUS.md; {}
    when it can't be read. A line with no `|` keeps its words whole as the
    reading tested (` / ` splits it too)."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    out = {}
    for line in text.splitlines():
        match = READING_RE.match(line)
        if not match:
            continue
        rest = match.group(2).strip()
        sep = "|" if "|" in rest else " / " if " / " in rest else None
        tested, other = (rest.split(sep, 1) if sep else (rest, ""))
        out.setdefault(art.condition_id(match.group(1)), (tested.strip(), other.strip()))
    return out


def note_readings(state, ad, tester, ids, seq):
    """Record the readings of each condition in `ids` the tester result
    `tester` returned as ambiguous; whether anything changed. Once per
    (tester, condition): a later tester's result on the same condition
    replaces it."""
    found = readings_in(ad / "acceptance" / "AMBIGUOUS.md")
    questions = state.setdefault("questions", [])
    changed = False
    for cid in ids:
        key = f"{READING}:{cid}"
        now = next((q for q in questions if q["key"] == key), None)
        if now is not None and now.get("tester") == tester["n"]:
            continue
        tested, other = found.get(cid, ("", ""))
        entry = {"key": key, "kind": READING, "id": cid, "tested": tested, "other": other,
                 "tester": tester["n"], "tester_seq": tester.get("seq", 0), "seq": seq}
        if now is not None:  # the readings it replaces, for the planner's last choice
            entry["earlier"] = (now.get("earlier") or []) + [
                {k: now.get(k) for k in ("tested", "other", "tester", "tester_seq")}]
        if now is None:
            questions.append(entry)
        else:
            questions[questions.index(now)] = entry
        changed = True
    return changed


def note_spec(state, ad, rec, items, seq):
    """Record the spec problems `items` ([(id, why)], none blocking) of the
    reviewer's result `rec`, once per result; whether anything changed."""
    questions = state.setdefault("questions", [])
    job = [rec["worker"], rec["n"]]
    if any(q.get("job") == job for q in questions):
        return False
    blocks = current_blocks(ad) or {}
    for cid, why in items:
        ident = cid if cid != MISSING else f"{MISSING}:{digest(why)}"
        questions.append({"key": f"{SPEC}:{rec['worker']}-{rec['n']}:{ident}",
                          "kind": SPEC, "id": cid, "why": why, "job": job,
                          "block": blocks.get(cid), "seq": seq})
    return bool(items)


def current_blocks(ad):
    """{condition id: its PLAN.md block}, or None when PLAN.md can't be read."""
    try:
        return contract.plan_parts(ad)[1]
    except contract.ContractError:
        return None


# ---------------------------------------------------------------- reading them back

def log(state):
    return [e for e in state.get("log") or [] if not e.get("aside")]


def planner_after(state, cid, after, before=None):
    """The first planner revision after seq `after` (and before `before`)
    whose brief named condition `cid`, or None."""
    for e in sorted(log(state), key=lambda e: e.get("seq", 0)):
        if e["worker"] != "planner" or e.get("mode") != "revise" or \
                e.get("status") != "ok" or e.get("seq", 0) <= after or \
                (before is not None and e.get("seq", 0) >= before):
            continue
        named = str((e.get("sets") or {}).get("ambiguous") or "")
        if re.search(r"(?<![\w])" + re.escape(cid) + r"(?![\w])", named):
            return e
    return None


def reading_of(e):
    reading = str(((e or {}).get("data") or {}).get("reading") or "").lower()
    return reading if reading in ("tester", "other") else None


def chosen(state, q):
    """The planner's decision on reading question `q`: (`tester` or `other`,
    the planner's job number); (None, its job number) for a decision that
    named no reading; (None, None) when none came after it."""
    e = planner_after(state, q["id"], q.get("tester_seq", 0))
    return (reading_of(e), e["n"]) if e else (None, None)


def last_choice(state, q):
    """The words of the planner's last decision before the tester's current
    readings (the one PLAN.md's Assumptions record), or None: for a reading
    whose planner decisions ran out."""
    earlier = q.get("earlier") or []
    if not earlier:
        return None
    prev = earlier[-1]
    e = planner_after(state, q["id"], prev.get("tester_seq", 0), q.get("tester_seq"))
    reading = reading_of(e)
    if reading is None:
        return None
    return prev.get("other") if reading == "other" else prev.get("tested")


def answered(state):
    """{question key: the user's words} for each question named in a Fix
    these first answer at the ready-for-review gate that the fixer carried
    out."""
    fixed = {o["seq"]: o for o in state.get("overrides") or []
             if o.get("gate") == "ready" and o.get("choice") == "fix"
             and o.get("status") == "fixed"}
    out = {}
    for g in state.get("gates") or []:
        if g.get("gate") == "ready" and g.get("choice") == "fix" and g["seq"] in fixed:
            for key in g.get("questions") or []:
                out[key] = (g.get("reason") or "").strip().splitlines()[0] \
                    if (g.get("reason") or "").strip() else ""
    return out


def marked_ready(state):
    """Whether the PR was marked ready for review (the `pr-ready` mark)."""
    return bool((state.get("marks") or {}).get("pr-ready"))


def naming(text, cid):
    """The lines of `text` that name condition `cid`."""
    pattern = re.compile(r"(?<![\w])" + re.escape(cid) + r"(?![\w])")
    return [ln.strip() for ln in (text or "").splitlines() if pattern.search(ln)]


def items(state, ad):
    """Each question not dropped, in the order raised, with its `status`,
    `digest`, `chosen` and `last` (a reading's), `words` (an answered
    one's) and `previously` (the outcome of a settled one on the same
    condition it follows). ContractError when PLAN.md can't be read."""
    questions = [dict(q) for q in state.get("questions") or []]
    if not questions:
        return []
    aside = {(e["worker"], e["n"]) for e in state.get("log") or [] if e.get("aside")}
    _, blocks, _, sections = contract.plan_parts(ad)
    copy = state.get("contract") or {}
    sealed = copy.get("conditions") or {}
    assumed = (copy.get("sections") or {}).get("Assumptions") if "sections" in copy else None
    said = answered(state)
    kept_ones = state.get("questions_kept") or {}
    ready = marked_ready(state)
    out, latest = [], {}
    for q in sorted(questions, key=lambda q: q.get("seq", 0)):
        if q["kind"] == READING:
            if ("acceptance-tester", q.get("tester")) in aside:
                continue
            q["chosen"], q["planner"] = chosen(state, q)
            q["last"] = last_choice(state, q) if q["planner"] is None else None
            q["digest"] = digest(READING, q["id"], q.get("tested"), q.get("other"),
                                 q["chosen"])
            then = sealed.get(q["id"])
            moved = then is not None and (
                blocks.get(q["id"]) != then
                or (assumed is not None and naming(assumed, q["id"])
                    != naming(sections.get("Assumptions"), q["id"])))
        else:
            if tuple(q.get("job") or ()) in aside:
                continue
            q["digest"] = digest(SPEC, q["id"], q.get("why"))
            moved = q["id"] != MISSING and q.get("block") is not None and \
                blocks.get(q["id"]) != q["block"]
        q["status"] = ("changed" if moved else "answered" if q["key"] in said
                       else "kept" if kept_ones.get(q["key"]) == q["digest"]
                       else "open")
        q["words"] = said.get(q["key"], "")
        q["after_ready"] = ready  # an open one raised after the PR was marked ready
        same = (q["kind"], q["id"] if q["id"] != MISSING else q.get("why"))
        earlier = latest.get(same)
        if earlier is not None:
            if earlier["status"] == "open":  # a later one replaces it
                out.remove(earlier)
                q["previously"] = earlier.get("previously")
            else:  # a settled one stays, with its outcome
                q["previously"] = outcome(earlier)
        latest[same] = q
        out.append(q)
    return out


def open_items(state, ad):
    return [q for q in items(state, ad) if q["status"] == "open"]


def checks_text(state, ad):
    """The coder's `checks_reading` line: each condition whose planner
    decisions ran out, so the checks' reading stands over what PLAN.md's
    Assumptions may say; "" when none. Fails (exit 2) on a PLAN.md that
    can't be read."""
    try:
        found = items(state, ad)
    except contract.ContractError as exc:
        raise Fail(f"cannot read the questions on the contract: {exc}",
                   CANNOT_RUN, "ERROR") from None
    parts = [f"{q['id']}: \"{short(q.get('tested'), 200)}\"" for q in found
             if q["kind"] == READING and q["planner"] is None and q["status"] == "open"
             and str(q.get("tested") or "").strip()]
    if not parts:
        return ""
    return ("the checks' reading stands for " + "; ".join(parts) + " (the planner's "
            "decisions ran out; PLAN.md's Assumptions may say the other)")


# ---------------------------------------------------------------- shown to people

def quoted(text, missing):
    return f"\"{short(text)}\"" if str(text or "").strip() else missing


def what(q):
    """One line saying what the question is, with no answer."""
    if q["kind"] == READING:
        other = quoted(q.get("other"), "the other reading in acceptance/AMBIGUOUS.md")
        tested = quoted(q.get("tested"), "the reading the acceptance tester tested "
                                         "(acceptance/AMBIGUOUS.md)")
        if q.get("chosen"):
            built, alt = (other, tested) if q["chosen"] == "other" else (tested, other)
            return (f"Condition {q['id']} reads two ways, and the planner chose {built}, "
                    f"not {alt}: the checks and the build follow it")
        if q.get("planner") is not None:
            return (f"Condition {q['id']} reads two ways ({tested} or {other}), and the "
                    f"planner's decision didn't say which: the checks test {tested}, and "
                    "the build follows them")
        if q.get("last"):
            return (f"Condition {q['id']} still reads two ways after the planner's "
                    f"decisions: the checks test {tested} (the other: {other}), while "
                    f"the planner's last decision chose \"{short(q['last'])}\", which "
                    "PLAN.md's Assumptions may record; the build follows the checks")
        return (f"Condition {q['id']} reads two ways, and the planner's decisions ran "
                f"out before it was asked: the checks test {tested}, not {other}, and "
                "the build follows them")
    who = f"{q['job'][0]} #{q['job'][1]}"
    if q["id"] == MISSING:
        return (f"The review ({who}) finds a criterion missing from the plan: "
                f"{short(q.get('why'))}. The build goes without it")
    return (f"The review ({who}) finds condition {q['id']} wrong as written: "
            f"{short(q.get('why'))}. The build meets it as written")


def before(q):
    """` (previously: <outcome>)` for a question that follows a settled one
    on the same condition, else ""."""
    return f" (previously: {q['previously']})" if q.get("previously") else ""


def gate_line(q):
    """The ready-for-review gate's decision line."""
    if q["kind"] == READING:
        return (what(q) + before(q) + ". Keep it, or answer Fix these first naming it "
                "to use the other reading (the fixer changes the condition, its checks "
                "and the code to it)")
    if q["id"] == MISSING:
        return (what(q) + before(q) + ". Leave it out, or answer Fix these first naming "
                "it to add it (the fixer adds the condition, its check and the code)")
    return (what(q) + before(q) + ". Keep PLAN.md as written, or answer Fix these first "
            "naming it and say how to change it (the fixer changes the condition, and "
            "its checks and the code as you say)")


def main_line(q):
    """The main gate's line for one raised since the ready-for-review gate."""
    keep = ("keeps the planner's reading" if q["kind"] == READING and q.get("chosen")
            else "keeps the checks' reading" if q["kind"] == READING
            else "keeps it out" if q["id"] == MISSING else "keeps PLAN.md as written")
    return f"Raised since the ready-for-review gate: {what(q)}{before(q)}. Merging {keep}"


def outcome(q):
    """What became of a settled question, for the gates' Checks and the PR."""
    if q["status"] == "changed":
        return "the condition changed since (shown as a change to the contract)"
    if q["status"] == "answered":
        return f"answered at the ready-for-review gate: \"{short(q['words'], 200)}\""
    if q["status"] == "kept":
        return ("kept at the ready-for-review gate" if q["kind"] == SPEC else
                "the reading confirmed at the ready-for-review gate")
    if q.get("after_ready"):
        return "raised after the PR was marked ready: for the user at the main gate"
    return "for the user to decide at the ready-for-review gate"


def settled_line(q):
    return f"{what(q)} — {outcome(q)}{before(q)}"


def built_reading(q):
    """The reading the build follows, before any answer."""
    return q.get("other") if q.get("chosen") == "other" else q.get("tested")


def pr_line(q):
    """The PR description's line: what the question is, and what the user
    answered, in words for a reviewer who never saw the gate."""
    if q["kind"] == READING and q["status"] == "answered":
        head = (f"Condition {q['id']} reads two ways ({quoted(q.get('tested'), 'one')} or "
                f"{quoted(q.get('other'), 'the other')}): built as the user answered")
    elif q["kind"] == READING:
        alt = q.get("tested") if q.get("chosen") == "other" else q.get("other")
        head = (f"Condition {q['id']} reads two ways: built as "
                + quoted(built_reading(q), "one of its readings")
                + (f", not {quoted(alt, '')}" if str(alt or "").strip() else ""))
    elif q["id"] == MISSING:
        head = (f"The review found a requirement missing from the plan: "
                f"{short(q.get('why'))}; built without it")
    else:
        head = (f"The review found condition {q['id']} wrong as written: "
                f"{short(q.get('why'))}; built as written")
    head += before(q)
    tail = {"changed": "the condition was changed since (see Changes to the contract)",
            "answered": f"the user answered: \"{short(q['words'], 200)}\"",
            "kept": "the user kept it" if q["kind"] == SPEC else "the user confirmed it"}
    if q["status"] in tail:
        return f"{head} — {tail[q['status']]}"
    if q.get("after_ready"):
        return f"{head} — raised after the PR left draft: for the user to decide before merging"
    return f"{head} — for the user to decide before the PR leaves draft"


def brief_text(state, ad, worker):
    """What the reviewer is told of the questions raised already, so it never
    raises one again (and judges a reading as the build follows it), or "".
    The coder (a correction for PR comments) is told what the user kept or
    answered, so it never undoes it. A PLAN.md that can't be read fails
    (exit 2), as at the gates."""
    try:
        found = items(state, ad)
    except contract.ContractError as exc:
        raise Fail(f"cannot read the questions on the contract: {exc}",
                   CANNOT_RUN, "ERROR") from None
    if worker == "coder":
        found = [q for q in found if q["status"] in ("kept", "answered")]
    else:
        found = [q for q in found if q["status"] != "changed"]
    if not found:
        return ""
    parts = []
    for q in found:
        if q["status"] == "answered":
            what_ = (f"condition {q['id']}" if q["id"] != MISSING else
                     f"a missing criterion ({short(q.get('why'), 120)})")
            parts.append(f"{what_}: the user answered \"{short(q['words'], 200)}\"")
        elif q["kind"] == READING:
            parts.append(f"condition {q['id']} read as \"{short(built_reading(q), 200)}\"")
        elif q["id"] == MISSING:
            parts.append(f"a missing criterion: {short(q.get('why'), 200)}")
        else:
            parts.append(f"condition {q['id']}: {short(q.get('why'), 200)}")
    if worker == "coder":
        return ("the user kept or answered these at the ready-for-review gate: "
                + "; ".join(parts))
    return ("raised already, for the user to decide at the ready-for-review gate (or "
            "decided there): " + "; ".join(parts) + ". Judge the change against PLAN.md "
            "as written, each reading as the build follows it, each answer as the user "
            "gave it")
