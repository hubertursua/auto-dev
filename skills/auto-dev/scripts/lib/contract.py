"""The contract changes made after the acceptance checks are sealed: the
coder's (agents/coder.md, _Changing the contract_), and the planner's or the
acceptance tester's when a plan revision touches it. Each is found by a diff
against the approved copy, never from what a worker says it changed.

The seal. When the acceptance checks are first committed (`commit-tests`),
state.json's `contract` keeps the approved copy: each PLAN.md condition's
words, Example, Edge, Verify by and Not automatable rows, PLAN.md's `Risk:`
and `Review effort:`, each MANIFEST.md check row, and the full text of each
check file. Workers are told never to edit state.json. It is a file any
worker with a shell could still write, so the scripts keep a stamp of the
copy (state's `contract_stamp`, noted again on each log entry) and `record`
refuses a coder's return, and `commit` refuses, when the copy no longer
matches it.

The diff (`diff`): PLAN.md, MANIFEST.md and the check files now against that
copy, compared as text, file by file, with no reading of any test language:
  - a condition added, changed (any of its fields, Not automatable rows
    included) or removed;
  - a sealed check file changed (any line, or a MANIFEST.md row naming it) or
    removed;
  - a check file added (a MANIFEST.md row naming a file the copy lacks), for
    a condition added during the build or an approved one; once recorded,
    its removal is a change too.
A change put back is no change: the item disappears.

Who changed it, and why. When a worker's result is recorded, each item it
moved (its digest differs from the brief's) is logged on its log entry with
the worker and the reason: the coder's from its deviations file (below), the
planner's and the tester's from their brief. `record` refuses a coder's change
with no reason. Only the fixer, acting on the user's words, changes the copy
itself: what it moved becomes approved and `kept`, and `record` refuses a
coder that changes a kept item again.

The coder's reasons are lines of its deviations file (deviations/coder-<n>.md),
beside its `- step <n>:` lines, one per changed file or condition:

    - check changed: `<path>` :: "<test name>" — <why>     (the name is optional)
    - check added: `<path>` — <why>
    - check removed: `<path>` — <why>
    - condition added: <id> — <why>
    - condition changed: <id> — <why>

A check line is matched by its path, a condition line by its id.

The gate summaries, the PR description, the reviewer's brief and `commit`
all read the same diff with the logged reasons. A diff that can't be read
(PLAN.md, MANIFEST.md or a check file unreadable) raises ContractError: the
callers refuse, or exit 2, never pass.
"""

import difflib
import hashlib
import json
import re
from pathlib import Path

from . import artifacts as art

CHECK, CHECK_ADDED, CHECK_REMOVED = "check changed", "check added", "check removed"
ADDED, CHANGED, REMOVED = "condition added", "condition changed", "condition removed"
CHECK_KINDS = (CHECK, CHECK_ADDED, CHECK_REMOVED)
LINE_RE = re.compile(r"^\s*[-*]\s+(check changed|check added|check removed|condition added|"
                     r"condition changed)\s*:\s*(.*)$", re.IGNORECASE)
DASH = r"\s+(?:—|–|--)\s+"
# `<path>` :: "<name>" — <why>: a name in quotes may hold a dash of its own.
CHECK_TARGET_RE = re.compile(r'^`([^`]+)`(?:\s*::\s*"(.*?)")?' + DASH + r"(.*)$")
PLAIN_TARGET_RE = re.compile(r"^(.*?)" + DASH + r"(.*)$")
# The Base run a check added during the build has in MANIFEST.md: it never ran
# on the code before the change, which did not have it.
ADDED_BASE = "not run (added during the build)"
FIELDS = ("text", "example", "edge", "verify", "not automatable")
FIELD_NAMES = {"text": "words", "example": "Example", "edge": "Edge",
               "verify": "Verify by", "not automatable": "Not automatable rows"}
CHECK_CELL = "Check (path :: test name)"
ORDER = (CHANGED, ADDED, REMOVED, CHECK, CHECK_REMOVED, CHECK_ADDED)
RISK_ORDER = {"standard": 0, "high": 1}
EFFORT_ORDER = {"high": 0, "xhigh": 1}
HUNK_LINES = 12  # changed lines a gate or brief shows of one file


class ContractError(Exception):
    """The diff can't be read: a file it compares is missing or malformed."""


# ---------------------------------------------------------------- the reasons

def is_line(line):
    return bool(LINE_RE.match(line))


def parse_line(line):
    """One deviation line as a contract reason, or None when it is another
    kind (`- step <n>:`): {kind, path, name, id, reason, line}. A line whose
    form can't be read has an empty reason."""
    match = LINE_RE.match(line)
    if not match:
        return None
    kind, rest = match.group(1).lower(), match.group(2).strip()
    item = {"kind": kind, "path": None, "name": "", "id": None, "reason": "",
            "line": line.strip()}
    if kind in CHECK_KINDS:
        found = CHECK_TARGET_RE.match(rest)
        if found:
            item.update(path=found.group(1).strip(), name=(found.group(2) or "").strip(),
                        reason=found.group(3).strip())
        else:
            item["path"] = (re.match(r"^`([^`]+)`", rest) or [None, None])[1]
    else:
        found = PLAIN_TARGET_RE.match(rest)
        target = found.group(1).strip() if found else rest
        item["id"] = art.condition_id(target) if target else None
        item["reason"] = found.group(2).strip() if found else ""
    return item


def parse(path):
    """The contract lines in one deviations file ([] when it can't be read)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    return [item for item in map(parse_line, text.splitlines()) if item]


def problems(items, plan=None):
    """What check-artifact reports about these lines."""
    try:
        ids = {c["id"] for c in art.spec_conditions(plan)} if plan else None
    except art.ArtifactError:
        ids = None
    out = []
    for item in items:
        if not item["reason"]:
            out.append(f"`{item['line']}` gives no reason: write ``- check changed: `<path>` "
                       ":: \"<test name>\" — <why>`` (the name optional), or `- condition "
                       "changed: <id> — <why>`")
        if item["kind"] in (ADDED, CHANGED) and ids is not None and item["id"] not in ids:
            out.append(f"`{item['line']}`: PLAN.md has no condition {item['id']}")
    return out


def covers(reason, item):
    """Whether a coder's reason line gives the reason for `item`."""
    if item["group"] == "condition":
        return reason["kind"] in (ADDED, CHANGED) and reason["id"] == item["id"]
    return reason["kind"] in CHECK_KINDS and reason["path"] == item["path"]


# ---------------------------------------------------------------- reading

def plan_text(ad):
    try:
        return art.read(Path(ad) / "PLAN.md")
    except art.ArtifactError as exc:
        raise ContractError(f"PLAN.md can't be read: {exc}") from None


def manifest(ad):
    """(check rows, Not automatable rows) of MANIFEST.md, each cell's
    whitespace evened."""
    try:
        found, na = art.manifest(Path(ad) / "acceptance" / "MANIFEST.md")
    except art.ArtifactError as exc:
        raise ContractError(f"acceptance/MANIFEST.md can't be read: {exc}") from None
    even = [{k: " ".join(str(v).split()) for k, v in r.items()} for r in found]
    return even, [" | ".join(" ".join(str(v).split()) for v in r.values()) for r in na]


def conditions(ad):
    """{id: {text, example, edge, verify, not automatable}} of PLAN.md, with
    MANIFEST.md's Not automatable rows for each."""
    try:
        found = art.spec_conditions(Path(ad) / "PLAN.md")
    except art.ArtifactError as exc:
        raise ContractError(f"PLAN.md's conditions can't be read: {exc}") from None
    _, na = manifest(ad)
    out = {}
    for c in found:
        mine = sorted(r for r in na if (r.split(" | ", 1)[0].split() or [""])[0]
                      and art.condition_id(r.split(" | ", 1)[0].split()[0]) == c["id"])
        out[c["id"]] = {"text": c["text"], "example": c["example"], "edge": c["edge"],
                        "verify": c["verify"], "not automatable": "; ".join(mine)}
    return out


def row_key(row):
    """(condition id, path, test name) of a MANIFEST.md row."""
    cell = row.get(CHECK_CELL, "")
    path = art.check_path(cell) or ""
    name = cell.split("::", 1)[-1].strip().strip('"').strip() if "::" in cell else ""
    return art.condition_id(row.get("#", "")), path, name


def read_check(wt, path):
    """A check file's text, None when it is gone; ContractError when it can't
    be read."""
    full = Path(wt) / path
    if not full.exists():
        return None
    try:
        return full.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ContractError(f"{path} can't be read: {exc}") from None


def snapshot(state, ad):
    """The contract as the files hold it now: what the seal keeps."""
    text = plan_text(ad)
    rows, _ = manifest(ad)
    paths = sorted({row_key(r)[1] for r in rows if row_key(r)[1]})
    return {"conditions": conditions(ad), "rows": rows, "risk": art.risk(text),
            "effort": art.review_effort(text),
            "files": {p: read_check(state["worktree"], p) for p in paths}}


def seal(state, ad):
    """Keep the approved contract in state, once: when the checks are first
    committed (or, in a run with none committed, at the coder's first brief)."""
    if state.get("contract") is None:
        try:
            state["contract"] = {**snapshot(state, ad), "kept": [], "added_files": []}
        except ContractError:
            return  # nothing to seal yet: the next try seals it
        stamp(state)


def stamp_of(copy):
    return hashlib.sha256(json.dumps(copy, sort_keys=True).encode()).hexdigest()


def stamp(state):
    """Note the copy's stamp, after a script changed it."""
    state["contract_stamp"] = stamp_of(state["contract"])


def stamp_problem(state):
    """Why the approved copy is not what the scripts last left, or None."""
    copy = state.get("contract")
    if copy is None:
        return None
    if stamp_of(copy) != state.get("contract_stamp"):
        return ("state.json's approved contract (`contract`) no longer matches the stamp "
                "the scripts left on it: something edited it by hand. Workers never edit "
                "state.json; tell the user")
    return None


def is_added(row):
    """Whether MANIFEST.md row `row` says it is a check added during the build."""
    return row.get("Base run", "").strip().lower().startswith(ADDED_BASE)


# ---------------------------------------------------------------- the diff

def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def hunks(old, new, limit=HUNK_LINES):
    """The changed lines from `old` to `new`, `-`/`+` first, at most `limit`,
    then a line saying how many more."""
    out = [ln for ln in difflib.unified_diff((old or "").splitlines(),
                                             (new or "").splitlines(), lineterm="", n=0)
           if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
    return out[:limit] + ([f"… {len(out) - limit} more changed lines"]
                          if len(out) > limit else [])


def diff(state, ad):
    """Every way the contract now differs from the approved copy, conditions
    changed, added and removed first, then check files changed, removed and
    added: [{group, kind, id or path, fields or text and rows, key,
    digest}]. [] before the seal. Raises ContractError when a file it compares
    can't be read."""
    copy = state.get("contract")
    if not copy:
        return []
    ad = Path(ad)
    items = []
    now = conditions(ad)
    approved = copy.get("conditions") or {}
    for cid, fields in now.items():
        old = approved.get(cid)
        if old is None:
            items.append({"group": "condition", "kind": ADDED, "id": cid,
                          "fields": {f: ("", fields[f]) for f in FIELDS if fields[f]}})
        elif any(old.get(f, "") != fields[f] for f in FIELDS):
            items.append({"group": "condition", "kind": CHANGED, "id": cid,
                          "fields": {f: (old.get(f, ""), fields[f]) for f in FIELDS
                                     if old.get(f, "") != fields[f]}})
    for cid, old in approved.items():
        if cid not in now:
            items.append({"group": "condition", "kind": REMOVED, "id": cid,
                          "fields": {f: (old.get(f, ""), "") for f in FIELDS if old.get(f)}})
    rows, _ = manifest(ad)
    sealed_rows = copy.get("rows") or []
    files = copy.get("files") or {}
    named = {row_key(r)[1] for r in rows if row_key(r)[1]}
    for path in sorted(set(files) | named | set(copy.get("added_files") or [])):
        text = read_check(state["worktree"], path)
        mine = sorted((r for r in rows if row_key(r)[1] == path), key=row_key)
        base = {"group": "check", "path": path, "rows": mine}
        if path in files:
            old_rows = sorted((r for r in sealed_rows if row_key(r)[1] == path), key=row_key)
            if text is None or not mine:
                items.append({**base, "kind": CHECK_REMOVED, "text": None,
                              "hunks": hunks(files[path], text)})
            elif text != files[path] or mine != old_rows:
                items.append({**base, "kind": CHECK, "text": text,
                              "hunks": hunks(files[path], text),
                              "rows_changed": mine != old_rows})
        elif text is None or not mine:
            items.append({**base, "kind": CHECK_REMOVED, "text": None, "hunks": []})
        else:
            items.append({**base, "kind": CHECK_ADDED, "text": text,
                          "conditions": sorted({row_key(r)[0] for r in mine})})
    items.sort(key=lambda i: ORDER.index(i["kind"]))
    for item in items:
        item["key"] = (f"condition:{item['id']}" if item["group"] == "condition"
                       else f"check:{item['path']}")
        item["digest"] = digest(item["kind"], item.get("fields"), item.get("text"),
                                item.get("rows"))
    return items


def digests(state, ad):
    """{key: digest} of the diff now, or None when it can't be read: what a
    brief keeps, so `record` tells what that job moved."""
    try:
        return {item["key"]: item["digest"] for item in diff(state, ad)}
    except ContractError:
        return None


def touched(before, after):
    """The keys whose item differs between two `digests` maps."""
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def lowered(state, ad):
    """What the coder lowered of PLAN.md's `Risk:` and `Review effort:`
    against the approved copy, as lines; raising is fine."""
    copy = state.get("contract") or {}
    text = plan_text(ad)
    out = []
    for name, now, old, order in (("Risk", art.risk(text), copy.get("risk"), RISK_ORDER),
                                  ("Review effort", art.review_effort(text),
                                   copy.get("effort"), EFFORT_ORDER)):
        if old in order and order.get(now, -1) < order[old]:
            out.append(f"PLAN.md's `{name}:` reads {now or 'nothing'}, below the {old} the "
                       "user approved: never lower it (raising it is fine)")
    return out


# ---------------------------------------------------------------- who and why

def logged(state):
    """{key: {digest, by, reason, n}}: the latest logged change to each item."""
    out = {}
    for entry in state.get("log") or []:
        for key, change in (entry.get("contract_by") or {}).items():
            out[key] = change
    return out


def with_reasons(state, ad):
    """The diff, each item with `reason`: who changed it to what it is now and
    why ({by, reason}), or None when no logged change matches it (an edit by
    hand)."""
    found = logged(state)
    out = []
    for item in diff(state, ad):
        change = found.get(item["key"])
        out.append({**item, "reason": change if change and change.get("digest") ==
                    item["digest"] else None})
    return out


def apply(state, ad, keys):
    """The fixer's change, on the user's words: take the items `keys` into the
    approved copy as they are now, and keep them. Every other worker's change
    stays in the diff."""
    copy = state.get("contract")
    if not copy or not keys:
        return
    snap = snapshot(state, ad)
    for key in keys:
        group, _, ident = key.partition(":")
        if group == "condition":
            if ident in snap["conditions"]:
                copy["conditions"][ident] = snap["conditions"][ident]
            else:
                copy["conditions"].pop(ident, None)
            continue
        copy["rows"] = [r for r in copy.get("rows") or [] if row_key(r)[1] != ident] + [
            r for r in snap["rows"] if row_key(r)[1] == ident]
        if ident in snap["files"] and snap["files"][ident] is not None:
            copy["files"][ident] = snap["files"][ident]
        else:
            copy["files"].pop(ident, None)
        copy["added_files"] = [p for p in copy.get("added_files") or [] if p != ident]
    copy["kept"] = sorted(set(copy.get("kept") or []) | set(keys))
    stamp(state)


def note_added(state, ad):
    """Remember each check file the coder added, so its removal is a change."""
    copy = state.get("contract")
    if not copy:
        return
    rows, _ = manifest(ad)
    new = {row_key(r)[1] for r in rows if row_key(r)[1]} - set(copy.get("files") or {})
    merged = sorted(set(copy.get("added_files") or []) | new)
    if merged != copy.get("added_files"):
        copy["added_files"] = merged
        stamp(state)


# ---------------------------------------------------------------- shown to people

def describe(item):
    """One line saying what changed, with no reason."""
    if item["group"] == "condition":
        cid, fields = item["id"], item["fields"]
        if item["kind"] == ADDED:
            return f"Condition {cid} added: \"{fields['text'][1]}\""
        if item["kind"] == REMOVED:
            return f"Condition {cid} removed (it read \"{fields['text'][0]}\")"
        return f"Condition {cid} changed: " + "; ".join(
            f"{FIELD_NAMES[f]} now \"{new}\", was \"{old}\"" for f, (old, new) in fields.items())
    verb = {CHECK: "changed", CHECK_REMOVED: "removed", CHECK_ADDED: "added"}[item["kind"]]
    line = f"Acceptance check file {verb}: `{item['path']}`"
    if item["kind"] == CHECK_ADDED:
        line += " (for " + ", ".join(item["conditions"]) + ")"
    elif item.get("hunks"):
        shown = [h for h in item["hunks"] if not h.startswith("…")][:3]
        line += " (" + " · ".join(f"`{h[:80]}`" for h in shown) + (
            f", {len(item['hunks']) - len(shown)} more" if len(item["hunks"]) > len(shown)
            else "") + ")"
    elif item.get("rows_changed"):
        line += " (its MANIFEST.md rows)"
    return line


def because(item):
    reason = item.get("reason")
    return (f" — {reason['reason']} ({reason['by']})" if reason
            else " — no reason recorded")


REVERSE = {ADDED: "drop it", CHANGED: "reverse it", REMOVED: "restore it",
           CHECK: "put the check back", CHECK_REMOVED: "restore the check",
           CHECK_ADDED: "drop the check"}


def gate_line(item):
    return (describe(item) + because(item) + ". Accept it, or answer Fix these first "
            f"naming it to {REVERSE[item['kind']]}")


def shown(items):
    """The items a gate lists: a check file added with a condition added
    comes with that condition."""
    added = {i["id"] for i in items if i["kind"] == ADDED}
    return [i for i in items if not (i["kind"] == CHECK_ADDED
                                     and set(i["conditions"]) <= added)]


def gate_items(state, ad):
    """One line per contract change in place now, for a gate summary."""
    return [gate_line(i) for i in shown(with_reasons(state, ad))]


def brief_text(state, ad):
    """The reviewer's contract_changes slot: each change, its reason, and a
    changed check file's lines, or `none`."""
    lines = []
    for item in with_reasons(state, ad):
        lines.append("- " + describe(item) + because(item))
        lines += [f"    {h}" for h in item.get("hunks") or []]
    return "\n".join(lines) or "none"


def kept_text(state):
    """The coder's and the reviewer's contract_kept slot: each item the user
    settled at a gate or a stop, as the approved copy holds it, or `none`."""
    copy = state.get("contract") or {}
    lines = []
    for key in copy.get("kept") or []:
        group, _, ident = key.partition(":")
        if group == "condition":
            words = (copy.get("conditions") or {}).get(ident, {}).get("text")
            lines.append(f"- condition {ident}: " + (f"\"{words}\"" if words else "removed"))
        else:
            lines.append(f"- check file `{ident}`: as the user left it"
                         if ident in (copy.get("files") or {}) else
                         f"- check file `{ident}`: removed")
    return "\n".join(lines) or "none"


def excuses(row, items):
    """Whether check-tests.py's ACCEPTANCE_* row `row` is on a check file the
    diff lists with its reason: the PR description lists that change instead."""
    if not row.get("Finding", "").strip("` ").upper().startswith("ACCEPTANCE_"):
        return False
    path = row.get("Location", "").strip("` ").partition(":")[0]
    return any(i["group"] == "check" and i["path"] == path and i.get("reason")
               for i in items)
