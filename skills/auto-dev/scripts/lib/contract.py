"""The contract changes the coder makes during the build (agents/coder.md,
_Changing the contract_): an acceptance check it changed, a condition it
added, a condition it changed.

Each is a line of the coder's deviations file (deviations/coder-<n>.md),
beside its `- step <n>:` lines:

    - check changed: `<path>` :: "<test name>" — <why the check was wrong>
    - condition added: <id> — <why the task needs it>
    - condition changed: <id> — <why>

A condition it added or changed also carries a line under it in PLAN.md
(`- Added during the build: <why>`, `- Changed during the build: <why>. Was:
<its words before>`), which art.spec_conditions reads as `added` and
`changed`; one a person restored after such a change carries `- Kept by the
user: <their words>` (`kept`), and the coder builds to it.

`record` refuses a coder's return that changed a committed check's lines or a
condition with no line naming it; `commit` accepts a changed check line only
when a recorded coder result names its file; the gate summaries list every
change before anything else, and the PR description shows each with its
reason. The checks stay diffed against the commit that sealed them
(lib/protected.py): a change is visible, never locked.
"""

import re
from pathlib import Path

from . import artifacts as art

CHECK, ADDED, CHANGED = "check changed", "condition added", "condition changed"
KINDS = (CHANGED, ADDED, CHECK)  # the order the gates list them in
LINE_RE = re.compile(r"^\s*[-*]\s+(check changed|condition added|condition changed)\s*:"
                     r"\s*(.*)$", re.IGNORECASE)
# The reason follows the first dash set off by spaces: an em or en dash, or `--`.
REASON_RE = re.compile(r"\s+(?:—|–|--)\s+")
# The Base run a check added during the build has in MANIFEST.md: it never ran
# on the code before the change, which did not have it.
ADDED_BASE = "not run (added during the build)"


def is_line(line):
    return bool(LINE_RE.match(line))


def parse_line(line):
    """One deviation line as a contract change, or None when it is another kind
    (`- step <n>:`): {kind, target, reason, path, name, id}."""
    match = LINE_RE.match(line)
    if not match:
        return None
    kind = match.group(1).lower()
    parts = REASON_RE.split(match.group(2).strip(), maxsplit=1)
    target, reason = parts[0].strip(), (parts[1].strip() if len(parts) > 1 else "")
    item = {"kind": kind, "target": target, "reason": reason, "path": None, "name": "",
            "id": None, "line": line.strip()}
    if kind == CHECK:
        item["path"] = art.check_path(target) or (
            target.split("::", 1)[0].strip().strip("`").strip() or None)
        if "::" in target:
            item["name"] = target.split("::", 1)[1].strip().strip('"').strip()
    else:
        item["id"] = art.condition_id(target) if target else None
    return item


def parse(path):
    """The contract changes in one deviations file, in its order ([] when it
    can't be read)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    return [item for item in map(parse_line, text.splitlines()) if item]


def problems(items, plan=None):
    """What is wrong with these contract lines: no reason, a check line naming
    no file, a condition line naming one PLAN.md (when given) doesn't have."""
    try:
        ids = {c["id"] for c in art.spec_conditions(plan)} if plan else None
    except art.ArtifactError:
        ids = None
    out = []
    for item in items:
        if not item["reason"]:
            out.append(f"`{item['line']}` gives no reason: end it with ` — <why>`")
        if item["kind"] == CHECK and not item["path"]:
            out.append(f"`{item['line']}` names no check file: `- check changed: `<path>` "
                       ":: \"<test name>\" — <why>`")
        if item["kind"] != CHECK and ids is not None and item["id"] not in ids:
            out.append(f"`{item['line']}`: PLAN.md has no condition {item['id']}")
    return out


def coder_jobs(state):
    """The coder jobs recorded in the run, in order: each one's changes are in
    the tree it left, whatever its status, so each one's record counts."""
    return [e["n"] for e in state.get("log") or [] if e["worker"] == "coder"]


def recorded(state, ad):
    """Every contract change the recorded coder results name, one per change
    (the latest job's line for a change named again), in the order made:
    [{kind, target, reason, path, name, id, n, file}]."""
    found = {}
    for n in coder_jobs(state):
        path = Path(ad) / "deviations" / f"coder-{n}.md"
        for item in parse(path):
            key = (item["kind"], item["path"] if item["kind"] == CHECK else item["id"],
                   item["name"])
            found.pop(key, None)
            found[key] = {**item, "n": n, "file": str(path)}
    return list(found.values())


def recorded_paths(state, ad):
    """The check files a recorded coder result says it changed."""
    return {item["path"] for item in recorded(state, ad) if item["kind"] == CHECK}


def snapshot(plan):
    """{id: [text, example, edge, verify]} of PLAN.md's conditions, or None
    when it can't be read: what a coder's brief compares its return with."""
    try:
        return {c["id"]: [c["text"], c["example"], c["edge"], c["verify"]]
                for c in art.spec_conditions(plan)}
    except (art.ArtifactError, OSError):
        return None


def conditions(plan):
    """{id: condition} of PLAN.md, {} when it can't be read."""
    try:
        return {c["id"]: c for c in art.spec_conditions(plan)}
    except (art.ArtifactError, OSError):
        return {}


def changed_now(state):
    """The check files whose sealed lines differ from their tests commit now
    (lib/protected.py), or None when that can't be read."""
    from . import protected
    shas = [c["sha"] for c in state.get("tests_commits") or []]
    if not shas or not state.get("worktree"):
        return set()
    try:
        found = protected.locations(state["worktree"], shas)
    except protected.GuardError:
        return None
    return {loc.rpartition(":")[0] if ":" in loc else loc for loc in found}


def gate_items(state, ad):
    """One line per contract change still in place, for a gate summary: the
    conditions changed, then the conditions added, then the checks changed.
    Each says who made it and why, and what the user can do about it. A change
    a person since reversed is left out: a check back as its tests commit has
    it, a condition PLAN.md marks `Kept by the user:` or no longer holds."""
    plan = conditions(Path(ad) / "PLAN.md")
    items = recorded(state, ad)
    broken = changed_now(state) if any(i["kind"] == CHECK for i in items) else set()
    out = []
    for kind in KINDS:
        for item in (i for i in items if i["kind"] == kind):
            who = f"coder #{item['n']}"
            if kind == CHECK:
                if broken is not None and item["path"] not in broken:
                    continue  # back as its tests commit has it
                name = f" › {item['name']}" if item["name"] else ""
                out.append(f"Acceptance check changed during the build ({who}): "
                           f"`{item['path']}`{name} — {item['reason']}. Accept it, or answer "
                           "Fix these first naming it to put the check back")
                continue
            cond = plan.get(item["id"])
            if cond is None or (cond["kept"] and not cond["changed"]
                                and not cond["added"]):
                continue  # a person since removed or restored it: nothing to decide
            if kind == ADDED:
                out.append(f"Condition {item['id']} added during the build ({who}): "
                           f"\"{cond['text']}\" — {item['reason']}. Accept it, or answer "
                           "Fix these first naming it to drop it")
            else:
                was = cond.get("changed") or ""
                was = was.split("Was:", 1)[1].strip() if "Was:" in was else ""
                out.append(f"Condition {item['id']} changed during the build ({who}): now "
                           f"\"{cond['text']}\"" + (f", was \"{was}\"" if was else "")
                           + f" — {item['reason']}. Accept it, or answer Fix these first "
                           "naming it to reverse it")
    return out


def is_added(row):
    """Whether MANIFEST.md row `row` is a check the coder added during the build
    (its Base run reads ADDED_BASE)."""
    return row.get("Base run", "").strip().lower().startswith(ADDED_BASE)
