"""The contract changes the coder makes during the build (agents/coder.md,
_Changing the contract_), found by a diff against the contract the user
approved, never from the coder's own word.

The seal. When the acceptance checks are first committed (`commit-tests`),
state.json's `contract` keeps the approved copy: each PLAN.md condition's
text, Example, Edge and Verify by, and each MANIFEST.md row. The coder can't
edit state.json. A later worker that may change the contract for the user (the
planner, the acceptance tester, the fixer) has its own change applied to the
copy when its result is recorded; the fixer's, being the user's, is also
marked `kept`, and a coder that changes a kept item again is refused.

The diff (`diff`): PLAN.md and MANIFEST.md now, and the check files in the
worktree, against the copy and the commit that sealed each check file.
  - A condition added (not in the copy), changed (any of the four fields
    differ) or removed.
  - A sealed check changed (its test's lines, found by its name in the file,
    or its MANIFEST.md row) or removed (its row, its test or its file gone).
    Lines a tests commit wrote that lie in no test found by name (an import,
    or a test whose name the file doesn't spell out) count as the file's own
    change, with no test name.
  - A check the coder added (a MANIFEST.md row the copy lacks), which belongs
    to a condition it added.
A coder that puts its change back makes the item disappear.

The reasons. Each change carries its reason as a line of the coder's
deviations file (deviations/coder-<n>.md), beside its `- step <n>:` lines:

    - check changed: `<path>` :: "<test name>" — <why the check was wrong>
    - check removed: `<path>` :: "<test name>" — <why>
    - condition added: <id> — <why the task needs it>
    - condition changed: <id> — <why>

They supply the reason only, matched by id, or by path and test name (a line
with no test name covers the file's own lines, and a removed file); what
changed comes from the diff. `record` refuses a coder's return that made a
change it finds no reason for in that job's file, or one the diff forbids (an
approved condition removed, a kept item changed, a check added for an
approved condition); `commit` refuses a sealed check changed with no reason
in any coder's file; and the gate summaries, the PR description and the
reviewer's brief all show the diff with its reasons.
"""

import hashlib
import json
import re
from pathlib import Path

from . import artifacts as art

CHECK, CHECK_REMOVED, CHECK_ADDED = "check changed", "check removed", "check added"
ADDED, CHANGED, REMOVED = "condition added", "condition changed", "condition removed"
LINE_RE = re.compile(r"^\s*[-*]\s+(check changed|check removed|condition added|"
                     r"condition changed)\s*:\s*(.*)$", re.IGNORECASE)
# The reason follows the first dash set off by spaces: an em or en dash, or `--`.
REASON_RE = re.compile(r"\s+(?:—|–|--)\s+")
# The Base run a check added during the build has in MANIFEST.md: it never ran
# on the code before the change, which did not have it.
ADDED_BASE = "not run (added during the build)"
FIELDS = ("text", "example", "edge", "verify")
FIELD_NAMES = {"text": "words", "example": "Example", "edge": "Edge",
               "verify": "Verify by"}
CHECK_CELL = "Check (path :: test name)"
ORDER = (CHANGED, ADDED, REMOVED, CHECK, CHECK_REMOVED, CHECK_ADDED)
# A line that starts a test in common stacks: where the test before it ends.
TEST_DEF_RE = re.compile(r"(\b(?:test|it|describe|context|specify)\s*[(.]"
                         r"|\bdef\s+test\w*|\bfunc\s+Test\w*|#\[test\]|@Test\b"
                         r"|^\s*test\s+\")")


# ---------------------------------------------------------------- the reasons

def is_line(line):
    return bool(LINE_RE.match(line))


def parse_line(line):
    """One deviation line as a contract change's reason, or None when it is
    another kind (`- step <n>:`): {kind, target, reason, path, name, id}."""
    match = LINE_RE.match(line)
    if not match:
        return None
    kind = match.group(1).lower()
    parts = REASON_RE.split(match.group(2).strip(), maxsplit=1)
    target, reason = parts[0].strip(), (parts[1].strip() if len(parts) > 1 else "")
    item = {"kind": kind, "target": target, "reason": reason, "path": None, "name": "",
            "id": None, "line": line.strip()}
    if kind in (CHECK, CHECK_REMOVED):
        item["path"] = art.check_path(target) or (
            target.split("::", 1)[0].strip().strip("`").strip() or None)
        if "::" in target:
            item["name"] = target.split("::", 1)[1].strip().strip('"').strip()
    else:
        item["id"] = art.condition_id(target) if target else None
    return item


def parse(path):
    """The contract lines in one deviations file, in its order ([] when it
    can't be read)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    return [item for item in map(parse_line, text.splitlines()) if item]


def problems(items, plan=None):
    """What check-artifact reports about these lines: no reason, a check line
    naming no file, a condition line naming one PLAN.md (when given) lacks."""
    try:
        ids = {c["id"] for c in art.spec_conditions(plan)} if plan else None
    except art.ArtifactError:
        ids = None
    out = []
    for item in items:
        if not item["reason"]:
            out.append(f"`{item['line']}` gives no reason: end it with ` — <why>`")
        if item["kind"] in (CHECK, CHECK_REMOVED) and not item["path"]:
            out.append(f"`{item['line']}` names no check file: `- check changed: `<path>` "
                       ":: \"<test name>\" — <why>`")
        if item["kind"] in (ADDED, CHANGED) and ids is not None and item["id"] not in ids:
            out.append(f"`{item['line']}`: PLAN.md has no condition {item['id']}")
    return out


def recorded(state, ad):
    """Every reason the recorded coder results give, oldest first, each with
    its job `n` and the `file` it is in."""
    out = []
    for n in [e["n"] for e in state.get("log") or [] if e["worker"] == "coder"]:
        path = Path(ad) / "deviations" / f"coder-{n}.md"
        out += [{**item, "n": n, "file": str(path)} for item in parse(path)
                if item["reason"]]
    return out


# ---------------------------------------------------------------- the copy

def conditions(plan):
    """{id: {text, example, edge, verify}} of PLAN.md, or None when it can't
    be read."""
    try:
        return {c["id"]: {f: c[f] for f in FIELDS} for c in art.spec_conditions(plan)}
    except (art.ArtifactError, OSError):
        return None


def rows(ad):
    """MANIFEST.md's check rows, each cell's whitespace evened, or None when
    it can't be read."""
    try:
        found, _ = art.manifest(Path(ad) / "acceptance" / "MANIFEST.md")
    except (art.ArtifactError, OSError):
        return None
    return [{k: " ".join(str(v).split()) for k, v in r.items()} for r in found]


def row_key(row):
    """(condition id, path, test name) of a MANIFEST.md row."""
    cell = row.get(CHECK_CELL, "")
    path = art.check_path(cell) or ""
    name = cell.split("::", 1)[-1].strip().strip('"').strip() if "::" in cell else ""
    return art.condition_id(row.get("#", "")), path, name


def snapshot(ad):
    """The contract as PLAN.md and MANIFEST.md hold it now."""
    return {"conditions": conditions(Path(ad) / "PLAN.md") or {}, "rows": rows(ad) or []}


def seal(state, ad):
    """Keep the approved contract in state, once: when the checks are first
    committed (or, in a run with none committed, at the coder's first brief)."""
    if state.get("contract") is None:
        state["contract"] = {**snapshot(ad), "kept": []}


def is_added(row):
    """Whether MANIFEST.md row `row` says it is a check added during the build."""
    return row.get("Base run", "").strip().lower().startswith(ADDED_BASE)


# ---------------------------------------------------------------- check files

def blob(wt, sha, path):
    from . import protected
    try:
        return protected.git(wt, "cat-file", "blob", f"{sha}:{path}")
    except protected.GuardError:
        return None


def read(wt, path):
    try:
        return (Path(wt) / path).read_text(encoding="utf-8", errors="surrogateescape")
    except OSError:
        return None


def spans(lines, names):
    """{name: (first, end)} 0-based: each test named in `lines`, from the
    first line naming it to the next line that starts a test or names another,
    less the blank lines before that."""
    starts = {}
    for name in names:
        if name and name not in starts:
            found = next((i for i, ln in enumerate(lines) if name in ln), None)
            if found is not None:
                starts[name] = found
    marks = sorted({i for i, ln in enumerate(lines) if TEST_DEF_RE.search(ln)}
                   | set(starts.values()))
    out = {}
    for name, first in starts.items():
        end = next((m for m in marks if m > first), len(lines))
        while end > first + 1 and not lines[end - 1].strip():
            end -= 1
        out[name] = (first, end)
    return out


def test_text(text, name, names):
    """The lines of test `name` in `text`, or None when the text doesn't name it."""
    if text is None:
        return None
    lines = text.splitlines()
    found = spans(lines, names).get(name)
    return None if found is None else "\n".join(lines[found[0]:found[1]])


def name_at(text, line, names):
    """The test whose lines hold 1-based `line` of `text`, or None."""
    for name, (first, end) in spans((text or "").splitlines(), names).items():
        if first < line <= end:
            return name
    return None


def sealed_refs(state):
    """{path: the last tests commit that touched it}."""
    from . import protected
    shas = [c["sha"] for c in state.get("tests_commits") or []]
    if not shas or not state.get("worktree"):
        return {}
    try:
        return protected.references(state["worktree"], shas)
    except protected.GuardError:
        return {}


def broken_lines(state):
    """{path: the line numbers a tests commit wrote that changed now, at that
    commit, or "missing"}."""
    from . import protected
    shas = [c["sha"] for c in state.get("tests_commits") or []]
    if not shas:
        return {}
    try:
        return protected.broken(state["worktree"], shas)
    except protected.GuardError:
        return {}


# ---------------------------------------------------------------- the diff

def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def key_of(item):
    if item["group"] == "condition":
        return f"condition:{item['id']}"
    return f"check:{item['path']}::{item['name']}"


def diff(state, ad):
    """Every way the contract now differs from the approved copy, conditions
    changed, added and removed first, then checks changed, removed and added:
    [{group, kind, id, or path, name and condition; fields (old, new) for a
    condition; key, digest}]. [] before the seal."""
    copy = state.get("contract")
    if not copy:
        return []
    ad = Path(ad)
    items = []
    now = conditions(ad / "PLAN.md")
    approved = copy.get("conditions") or {}
    if now is not None:
        for cid, fields in now.items():
            old = approved.get(cid)
            if old is None:
                items.append({"group": "condition", "kind": ADDED, "id": cid,
                              "fields": {f: ("", fields[f]) for f in FIELDS}})
            elif any(old.get(f, "") != fields[f] for f in FIELDS):
                items.append({"group": "condition", "kind": CHANGED, "id": cid,
                              "fields": {f: (old.get(f, ""), fields[f]) for f in FIELDS
                                         if old.get(f, "") != fields[f]}})
        for cid, old in approved.items():
            if cid not in now:
                items.append({"group": "condition", "kind": REMOVED, "id": cid,
                              "fields": {f: (old.get(f, ""), "") for f in FIELDS}})
    current = rows(ad)
    if current is not None:
        items += check_items(state, copy.get("rows") or [], current)
    items.sort(key=lambda i: ORDER.index(i["kind"]))
    for item in items:
        item["key"] = key_of(item)
        item["digest"] = digest(item["kind"], item.get("fields"), item.get("text"),
                                item.get("row"))
    return items


def check_items(state, sealed_rows, current):
    wt = state["worktree"]
    refs = sealed_refs(state)
    broken = broken_lines(state)
    now_by = {row_key(r): r for r in current}
    sealed_by = {row_key(r): r for r in sealed_rows}
    items = []
    for path in sorted({k[1] for k in list(sealed_by) + list(now_by) if k[1]}):
        names = sorted({k[2] for k in list(sealed_by) + list(now_by) if k[1] == path})
        now_text = read(wt, path)
        ref = refs.get(path)
        ref_text = blob(wt, ref, path) if ref else None
        ref_lines = (ref_text or "").splitlines()
        located = spans(ref_lines, names)
        for key in [k for k in sealed_by if k[1] == path]:
            cid, _, name = key
            base = {"group": "check", "path": path, "name": name, "condition": cid}
            row = now_by.get(key)
            new_t = test_text(now_text, name, names)
            if row is None or now_text is None or (name in located and new_t is None):
                items.append({**base, "kind": CHECK_REMOVED, "text": None, "row": row})
            elif row != sealed_by[key] or (name in located and new_t != test_text(
                    ref_text, name, names)):
                items.append({**base, "kind": CHECK, "text": new_t, "row": row})
        hit = broken.get(path)
        if hit and hit != "missing" and now_text is not None:
            inside = {i + 1 for first, end in located.values() for i in range(first, end)}
            outside = [n for n in hit if n not in inside]
            if outside:
                now_lines = now_text.splitlines()
                kept = {i for first, end in spans(now_lines, list(located)).values()
                        for i in range(first, end)}
                items.append({"group": "check", "path": path, "name": "",
                              "condition": None, "kind": CHECK, "row": None,
                              "text": "\n".join(ln for i, ln in enumerate(now_lines)
                                                if i not in kept)})
        for key in [k for k in now_by if k[1] == path and k not in sealed_by]:
            text = test_text(now_text, key[2], names)
            items.append({"group": "check", "path": path, "name": key[2],
                          "condition": key[0], "kind": CHECK_ADDED, "row": now_by[key],
                          "text": now_text if text is None else text})
    return items


def digests(state, ad):
    """{key: digest} of the diff now: what a brief keeps, so `record` tells
    what that job changed from what was there before it."""
    return {item["key"]: item["digest"] for item in diff(state, ad)}


def touched(before, after):
    """The keys whose item differs between two `digests` maps."""
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def covers(reason, item):
    """Whether recorded line `reason` gives the reason for `item`."""
    if item["group"] == "condition":
        return reason["kind"] in (ADDED, CHANGED) and reason["id"] == item["id"]
    if reason["kind"] not in (CHECK, CHECK_REMOVED) or reason["path"] != item["path"]:
        return False
    if not item["name"]:  # the file's own lines: any line for the file
        return True
    if not reason["name"]:  # a file removed whole
        return item["kind"] == CHECK_REMOVED and reason["kind"] == CHECK_REMOVED
    return reason["name"] == item["name"]


def reason_for(item, reasons):
    """The latest of `reasons` for `item` (a check the coder added: its own
    `check changed` line, else its condition's), or None."""
    found = [r for r in reasons if covers(r, item)]
    if not found and item["kind"] == CHECK_ADDED:
        found = [r for r in reasons if r["kind"] == ADDED and r["id"] == item["condition"]]
    return found[-1] if found else None


def with_reasons(state, ad):
    """The diff, each item with its `reason` (the recorded line, or None)."""
    reasons = recorded(state, ad)
    return [{**item, "reason": reason_for(item, reasons)} for item in diff(state, ad)]


def apply(state, ad, keys, keep=False):
    """Take the items `keys` into the approved copy as they are now: another
    worker's change for the user (the planner's, the tester's, the fixer's).
    With `keep`, the user's own (the fixer's): `record` refuses a coder that
    changes them again."""
    copy = state.get("contract")
    if not copy or not keys:
        return
    now = conditions(Path(ad) / "PLAN.md") or {}
    current = rows(ad) or []
    approved = copy.setdefault("conditions", {})
    for key in keys:
        group, _, ident = key.partition(":")
        if group == "condition":
            if ident in now:
                approved[ident] = now[ident]
            else:
                approved.pop(ident, None)
            continue
        path, _, name = ident.partition("::")
        same = [r for r in current if row_key(r)[1:] == (path, name)] if name else []
        copy["rows"] = [r for r in copy.get("rows") or []
                        if not name or row_key(r)[1:] != (path, name)] + same
    if keep:
        copy["kept"] = sorted(set(copy.get("kept") or []) | set(keys))


# ---------------------------------------------------------------- shown to people

def describe(item):
    """One line saying what changed, with no reason."""
    if item["group"] == "condition":
        cid, fields = item["id"], item["fields"]
        if item["kind"] == ADDED:
            return f"Condition {cid} added during the build: \"{fields['text'][1]}\""
        if item["kind"] == REMOVED:
            return f"Condition {cid} removed during the build (it read \"{fields['text'][0]}\")"
        return f"Condition {cid} changed during the build: " + "; ".join(
            f"{FIELD_NAMES[f]} now \"{new}\", was \"{old}\""
            for f, (old, new) in fields.items())
    where = f"`{item['path']}`" + (f" › {item['name']}" if item["name"] else
                                   " (its lines outside a named test)")
    verb = {CHECK: "changed", CHECK_REMOVED: "removed", CHECK_ADDED: "added"}[item["kind"]]
    return f"Acceptance check {verb} during the build: {where}"


def because(item):
    reason = item.get("reason")
    return (f" — {reason['reason']} (coder #{reason['n']})" if reason
            else " — no reason recorded")


REVERSE = {ADDED: "drop it", CHANGED: "reverse it", REMOVED: "restore it",
           CHECK: "put the check back", CHECK_REMOVED: "restore the check"}


def shown(items):
    """The items a gate lists: a check the coder added comes with the
    condition it added."""
    return [i for i in items if i["kind"] != CHECK_ADDED]


def gate_line(item):
    return (describe(item) + because(item) + ". Accept it, or answer Fix these first "
            f"naming it to {REVERSE[item['kind']]}")


def gate_items(state, ad):
    """One line per contract change in place now, for a gate summary."""
    return [gate_line(i) for i in shown(with_reasons(state, ad))]


def brief_text(state, ad):
    """The reviewer's contract_changes slot: each change with its reason and
    where to see it, or `none`."""
    refs = sealed_refs(state)
    lines = []
    for item in with_reasons(state, ad):
        line = "- " + describe(item) + because(item)
        if item["group"] == "check" and refs.get(item["path"]):
            line += (f"; `git -C {state['worktree']} diff {refs[item['path']]} -- "
                     f"{item['path']}` shows it")
        lines.append(line)
    return "\n".join(lines) or "none"


def excuses(state, row, items):
    """Whether check-tests.py's integrity row `row` (ACCEPTANCE_MODIFIED at
    `path:line` of the sealed file, or ACCEPTANCE_MISSING at `path`) is a
    change the diff lists with its reason: the test at that line, or every
    removed test of a missing file. The PR description lists the change in its
    place; a finding on another test of the same file stays."""
    if not row.get("Finding", "").strip("` ").upper().startswith("ACCEPTANCE_"):
        return False
    path, _, line = row.get("Location", "").strip("` ").partition(":")
    mine = [i for i in items if i["group"] == "check" and i["path"] == path
            and i["kind"] in (CHECK, CHECK_REMOVED)]
    if not line.lstrip("-").isdigit():
        return bool(mine) and all(i.get("reason") for i in mine)
    names = sorted({row_key(r)[2] for r in (state.get("contract") or {}).get("rows") or []
                    if row_key(r)[1] == path})
    ref = sealed_refs(state).get(path)
    name = name_at(blob(state["worktree"], ref, path) if ref else None,
                   int(line.lstrip("-")), names) or ""
    return any(i["name"] == name and i.get("reason") for i in mine)
