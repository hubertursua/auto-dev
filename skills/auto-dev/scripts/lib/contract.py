"""The contract changes made after the acceptance checks are sealed, shown to
the people who judge them: found by a diff against a sealed copy, never from
what a worker says it changed, and never refused by a script. The reviewer
judges each one (templates/rubric.md, _The coder's contract changes_), and
the gates show each one to the user, who accepts it or has it put back.

The seal. When the acceptance checks are first committed (`commit-tests`),
state.json's `contract` keeps a copy that never changes afterwards: each
PLAN.md condition's whole block (its item line and every line under it), the
rest of the Conditions and Security/Compliance sections, `Risk:` and `Review
effort:`, every MANIFEST.md row (Not automatable ones too), and each check
file's bytes (their sha256, and their text, decoded with replacement
characters, for display). A seal that can't read something fails (exit 2),
never seals part. Workers are told never to edit state.json; the scripts
keep a stamp of the copy (`contract_stamp`), which catches an accidental
edit (shown at the gates), not a worker set on forging it.

The diff (`diff`): the files now against the sealed copy, always and only.
  - A condition added, changed (its old and new block) or removed; any other
    line of those sections changed; `Risk:` or `Review effort:` lowered.
  - A check file changed (its changed lines, bounded), removed, added, or
    moved: a sealed file whose rows now name another path is compared with
    that path's text, so a rename shows the real edit.
  - A MANIFEST.md row added, changed or removed (beside a check file that
    only changed), a Not automatable row added or removed.
  - The sealed copy itself edited (its stamp no longer matches).
An item put back as sealed drops out on its own: that is how a reversal works.
A file the diff needs that can't be read raises ContractError; the reader
that needs it (a gate, the PR description, a brief) exits 2, never shows the
change as empty.

The reasons. Each item shows every reason given for it: the coder's lines in
its deviations files (all of its jobs; a check line matched by path, a
condition line by id), and each planner, tester or fixer job that moved it
(state's `contract_log`, noted when its result is recorded: the brief's mode
and direction, or the user's words for the fixer). An item with none shows
"no reason given". The coder's lines, read leniently (`-`, `—` or `:`
between the parts, backticks optional):

    - check changed: `<path>` :: "<test name>" — <why>     (the name optional)
    - check added: `<path>` — <why>
    - check removed: `<path>` — <why>
    - condition added: <id> — <why>
    - condition changed: <id> — <why>

What a fixer job changed, on the user's words, is also noted as kept
(state's `contract_kept`): the coder and the reviewer are told, and the
reviewer treats the coder changing it again as a must-fix.
"""

import difflib
import hashlib
import json
import re
from pathlib import Path

from . import artifacts as art

CONDITION_ADDED, CONDITION_CHANGED, CONDITION_REMOVED = (
    "condition added", "condition changed", "condition removed")
PLAN_TEXT, LOWERED, EDITED = "conditions text changed", "lowered", "sealed copy edited"
FILE_CHANGED, FILE_ADDED, FILE_REMOVED, FILE_MOVED = (
    "check file changed", "check file added", "check file removed", "check file moved")
ROW_ADDED, ROW_CHANGED, ROW_REMOVED = "row added", "row changed", "row removed"
NA_ADDED, NA_REMOVED = "not automatable row added", "not automatable row removed"
FILE_KINDS = (FILE_CHANGED, FILE_ADDED, FILE_REMOVED, FILE_MOVED)
ORDER = (EDITED, CONDITION_CHANGED, CONDITION_ADDED, CONDITION_REMOVED, PLAN_TEXT, LOWERED,
         FILE_CHANGED, FILE_MOVED, FILE_REMOVED, FILE_ADDED, ROW_CHANGED, ROW_ADDED,
         ROW_REMOVED, NA_ADDED, NA_REMOVED)
SECTIONS = ("Conditions", "Security/Compliance criteria")
# The Base run a check added during the build has in MANIFEST.md: it never ran
# on the code before the change, which did not have it.
ADDED_BASE = "not run (added during the build)"
CHECK_CELL = "Check (path :: test name)"
RISK_ORDER = {"standard": 0, "high": 1}
EFFORT_ORDER = {"high": 0, "xhigh": 1}
HUNK_LINES = 12  # changed lines shown of one file
LINE_RE = re.compile(r"^\s*[-*]\s+(check|condition)\s+(changed|added|removed|moved)\b"
                     r"\s*[:—–-]*\s*(.*)$", re.IGNORECASE)
SEPARATOR_RE = re.compile(r"^\s*(?:—|–|--|-|:)\s*")


class ContractError(Exception):
    """A file the diff needs can't be read."""


# ---------------------------------------------------------------- the reasons

def is_line(line):
    return bool(LINE_RE.match(line))


def parse_line(line):
    """One deviation line as a contract reason, or None when it is another
    kind (`- step <n>:`): {kind, path, name, id, reason, line}."""
    match = LINE_RE.match(line)
    if not match:
        return None
    noun, verb, rest = match.group(1).lower(), match.group(2).lower(), match.group(3).strip()
    item = {"kind": f"{noun} {verb}", "path": None, "name": "", "id": None, "reason": "",
            "line": line.strip()}
    if noun == "check":
        if rest.startswith("`"):
            path, _, rest = rest[1:].partition("`")
        else:
            found = re.match(r"(\S+?)(?=\s|::|$)", rest)
            path, rest = (found.group(1), rest[found.end():]) if found else ("", "")
        item["path"] = path.strip() or None
        rest = rest.strip()
        if rest.startswith("::"):
            rest = rest[2:].strip()
            if rest.startswith('"'):
                name, _, rest = rest[1:].partition('"')
            else:
                found = re.search(r"\s+(?:—|–|--|-|:)\s*", rest)
                name, rest = (rest[:found.start()], rest[found.start():]) if found \
                    else (rest, "")
            item["name"] = name.strip()
    else:
        found = re.match(r"`?([A-Za-z]*\d+)`?", rest)
        item["id"] = art.condition_id(found.group(1)) if found else None
        rest = rest[found.end():] if found else rest
    item["reason"] = SEPARATOR_RE.sub("", rest, count=1).strip()
    return item


def parse(path):
    """The contract lines in one deviations file ([] when it can't be read)."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [item for item in map(parse_line, text.splitlines()) if item]


def problems(items, plan=None):
    """What check-artifact notes about these lines: a line with no reason, a
    condition line naming one PLAN.md (when given) lacks."""
    try:
        ids = {c["id"] for c in art.spec_conditions(plan)} if plan else None
    except art.ArtifactError:
        ids = None
    out = []
    for item in items:
        if not item["reason"]:
            out.append(f"`{item['line']}` gives no reason: end it with ` — <why>`")
        if item["kind"].startswith("condition") and ids is not None and \
                item["id"] not in ids and item["kind"] != "condition removed":
            out.append(f"`{item['line']}`: PLAN.md has no condition {item['id']}")
    return out


# ---------------------------------------------------------------- reading

def plan_parts(ad):
    """(PLAN.md's text, {id: the condition's whole block}, the rest of the
    Conditions and Security/Compliance sections), or ContractError."""
    try:
        text = art.read(Path(ad) / "PLAN.md")
    except art.ArtifactError as exc:
        raise ContractError(f"PLAN.md can't be read: {exc}") from None
    blocks, rest = {}, []
    for name in SECTIONS:
        body = art.find_section(text, name)
        if body is None:
            if name == SECTIONS[0]:
                raise ContractError("PLAN.md has no `## Conditions` section")
            continue
        current = None
        for line in body.splitlines():
            match = art.SPEC_ITEM_RE.match(line)
            if match:
                current = art.condition_id(match.group(1))
                blocks[current] = [line.rstrip()] if current not in blocks else \
                    blocks[current] + [line.rstrip()]
            elif current is not None and (line.startswith((" ", "\t")) or not line.strip()):
                blocks[current].append(line.rstrip())
            else:
                current = None
                rest.append(line.rstrip())
    return (text, {cid: "\n".join(lines).strip() for cid, lines in blocks.items()},
            "\n".join(ln for ln in rest if ln.strip()))


def manifest(ad):
    """(check rows, Not automatable rows) of MANIFEST.md, each cell's
    whitespace evened; ContractError when it can't be read."""
    try:
        found, na = art.manifest(Path(ad) / "acceptance" / "MANIFEST.md")
    except art.ArtifactError as exc:
        raise ContractError(f"acceptance/MANIFEST.md can't be read: {exc}") from None
    rows = [{k: " ".join(str(v).split()) for k, v in r.items()} for r in found]
    return rows, sorted(" | ".join(" ".join(str(v).split()) for v in r.values()) for r in na)


def row_key(row):
    """(condition id, path, test name) of a MANIFEST.md row."""
    cell = row.get(CHECK_CELL, "")
    path = art.check_path(cell) or ""
    name = cell.split("::", 1)[-1].strip().strip('"').strip() if "::" in cell else ""
    return art.condition_id(row.get("#", "")), path, name


def read_bytes(wt, path):
    """A check file's bytes, None when it is gone; ContractError when it can't
    be read (a folder, no permission)."""
    full = Path(wt) / path
    if not full.exists():
        return None
    try:
        return full.read_bytes()
    except OSError as exc:
        raise ContractError(f"{path} can't be read: {exc}") from None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def as_text(data):
    return data.decode("utf-8", errors="replace")


def seal(state, ad):
    """Keep the sealed copy in state, once: when the checks are first
    committed. ContractError when something can't be read: nothing is sealed."""
    if state.get("contract") is not None:
        return
    text, blocks, rest = plan_parts(ad)
    rows, na = manifest(ad)
    files = {}
    for path in sorted({row_key(r)[1] for r in rows if row_key(r)[1]}):
        data = read_bytes(state["worktree"], path)
        if data is None:
            raise ContractError(f"{path}, a check file MANIFEST.md names, is not in the "
                                "worktree")
        files[path] = {"sha": sha(data), "text": as_text(data)}
    state["contract"] = {"conditions": blocks, "rest": rest, "risk": art.risk(text),
                         "effort": art.review_effort(text), "rows": rows, "na": na,
                         "files": files}
    state["contract_stamp"] = stamp_of(state["contract"])


def stamp_of(copy):
    return hashlib.sha256(json.dumps(copy, sort_keys=True).encode()).hexdigest()


def sealed_conditions(state):
    """The condition ids of the sealed copy, or None before the seal."""
    copy = state.get("contract")
    return None if copy is None else set(copy.get("conditions") or {})


def is_added(row):
    """Whether MANIFEST.md row `row` says it is a check added during the build."""
    return row.get("Base run", "").strip().lower().startswith(ADDED_BASE)


# ---------------------------------------------------------------- the diff

def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def hunks(old, new, limit=HUNK_LINES):
    """The changed lines from `old` to `new`, at most `limit`, then a line
    saying how many more."""
    out = [ln for ln in difflib.unified_diff((old or "").splitlines(),
                                             (new or "").splitlines(), lineterm="", n=0)
           if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
    return out[:limit] + ([f"… {len(out) - limit} more changed lines"]
                          if len(out) > limit else [])


def item(kind, key, **fields):
    return {"kind": kind, "key": key, **fields}


def diff(state, ad):
    """Every way the files now differ from the sealed copy, in the order the
    gates list them: [{kind, key, …, digest}]. [] before the seal.
    ContractError when a file it needs can't be read."""
    copy = state.get("contract")
    if not copy:
        return []
    wt = state["worktree"]
    items = []
    if stamp_of(copy) != state.get("contract_stamp"):
        items.append(item(EDITED, "edited"))
    text, blocks, rest = plan_parts(ad)
    old_blocks = copy.get("conditions") or {}
    for cid in sorted(set(blocks) | set(old_blocks), key=sort_key):
        old, new = old_blocks.get(cid), blocks.get(cid)
        kind = (CONDITION_ADDED if old is None else CONDITION_REMOVED if new is None
                else CONDITION_CHANGED if old != new else None)
        if kind:
            items.append(item(kind, f"condition:{cid}", id=cid, old=old or "", new=new or ""))
    if rest != copy.get("rest", ""):
        items.append(item(PLAN_TEXT, "conditions-text", old=copy.get("rest", ""), new=rest))
    for name, now, old, order in (("Risk", art.risk(text), copy.get("risk"), RISK_ORDER),
                                  ("Review effort", art.review_effort(text),
                                   copy.get("effort"), EFFORT_ORDER)):
        if old in order and order.get(now, -1) < order[old]:
            items.append(item(LOWERED, f"lowered:{name}", id=name, old=old, new=now or ""))
    rows, na = manifest(ad)
    items += file_items(wt, copy, rows)
    covered = {p for i in items if i["kind"] in (FILE_ADDED, FILE_REMOVED, FILE_MOVED)
               for p in (i["path"], i.get("to"))}
    old_rows = {row_key(r): r for r in copy.get("rows") or []}
    now_rows = {row_key(r): r for r in rows}
    for key in sorted(set(old_rows) | set(now_rows)):
        if key[1] in covered:
            continue
        old, new = old_rows.get(key), now_rows.get(key)
        kind = (ROW_ADDED if old is None else ROW_REMOVED if new is None
                else ROW_CHANGED if old != new else None)
        if kind:
            items.append(item(kind, "row:" + "|".join(key), id=key[0], path=key[1],
                              name=key[2], old=old, new=new))
    for row in sorted(set(na) ^ set(copy.get("na") or [])):
        kind = NA_ADDED if row in na else NA_REMOVED
        cid = art.condition_id((row.split(" | ", 1)[0].split() or [""])[0])
        items.append(item(kind, f"na:{row}", id=cid, row=row))
    items.sort(key=lambda i: ORDER.index(i["kind"]))
    for i in items:
        i["digest"] = digest(i["kind"], i.get("old"), i.get("new"), i.get("sha"),
                             i.get("row"), i.get("to"))
    return items


def file_items(wt, copy, rows):
    sealed = copy.get("files") or {}
    old_rows = copy.get("rows") or []
    named = {row_key(r)[1] for r in rows if row_key(r)[1]}
    now = {p: read_bytes(wt, p) for p in sorted(set(sealed) | named)}
    items, targets = [], set()
    for path, kept in sealed.items():
        data = now[path]
        if data is None or path not in named:
            mine = {(row_key(r)[0], row_key(r)[2]) for r in old_rows if row_key(r)[1] == path}
            to = next((q for q in sorted(named - set(sealed) - targets)
                       if mine & {(row_key(r)[0], row_key(r)[2]) for r in rows
                                  if row_key(r)[1] == q} and now[q] is not None), None)
            if to is not None:
                targets.add(to)
                items.append(item(FILE_MOVED, f"file:{path}", path=path, to=to,
                                  sha=sha(now[to]),
                                  hunks=hunks(kept["text"], as_text(now[to]))))
            else:
                items.append(item(FILE_REMOVED, f"file:{path}", path=path, sha=None,
                                  hunks=[]))
        elif sha(data) != kept["sha"]:
            items.append(item(FILE_CHANGED, f"file:{path}", path=path, sha=sha(data),
                              hunks=hunks(kept["text"], as_text(data)) or [
                                  ("(its bytes changed where the text shown has "
                                  "replacement characters)")]))
    for path in sorted(named - set(sealed) - targets):
        data = now[path]
        conditions = sorted({row_key(r)[0] for r in rows if row_key(r)[1] == path})
        items.append(item(FILE_ADDED, f"file:{path}", path=path, conditions=conditions,
                          sha=sha(data) if data is not None else None,
                          hunks=hunks("", as_text(data)) if data is not None else []))
    return items


def sort_key(cid):
    return (art.is_security(cid), int(re.sub(r"\D", "", cid) or 0))


def digests(state, ad):
    """{key: digest} of the diff now, or None when it can't be read: what a
    brief notes, so its result can be attributed the items it moved."""
    try:
        return {i["key"]: i["digest"] for i in diff(state, ad)}
    except ContractError:
        return None


def touched(before, after):
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


# ---------------------------------------------------------------- who and why

def coder_lines(state, ad):
    """Every coder's reason line, each with the job `n`."""
    out = []
    for n in [e["n"] for e in state.get("log") or [] if e["worker"] == "coder"]:
        path = Path(ad) / "deviations" / f"coder-{n}.md"
        out += [{**line, "n": n} for line in parse(path) if line["reason"]]
    return out


def matches(line, i):
    """Whether coder line `line` gives a reason for item `i`."""
    if line["kind"].startswith("check"):
        return bool(line["path"]) and line["path"] in (i.get("path"), i.get("to"))
    return bool(line["id"]) and line["id"] == i.get("id")


def with_reasons(state, ad):
    """The diff, each item with `reasons`: [{by, reason}], every one given."""
    lines = coder_lines(state, ad)
    logged = state.get("contract_log") or []
    out = []
    for i in diff(state, ad):
        reasons = [{"by": f"coder #{ln['n']}", "reason": ln["reason"]}
                   for ln in lines if matches(ln, i)]
        reasons += [{"by": e["by"], "reason": e["reason"]} for e in logged
                    if e["key"] == i["key"]]
        seen, unique = set(), []
        for r in reasons:
            if (r["by"], r["reason"]) not in seen:
                seen.add((r["by"], r["reason"]))
                unique.append(r)
        out.append({**i, "reasons": unique})
    return out


def note_job(state, ad, worker, issued, data):
    """After a planner, tester or fixer result: log each item it moved, with
    who and why, beside the earlier ones; a fixer's, on the user's words, is
    kept too."""
    before = issued.get("contract_before")
    if before is None or not state.get("contract"):
        return
    after = digests(state, ad)
    if after is None:
        return
    sets = issued.get("sets") or {}
    mode = issued.get("mode")
    if worker == "fixer":
        if data.get("status") != "ok" or data.get("next") != "FIXED":
            return  # what it changed is put back
        by = f"the fixer #{issued['n']}, on the user's words"
        why = str(sets.get("instruction") or "the user's instruction").splitlines()[0]
    elif worker == "planner":
        direction = str(sets.get("direction") or "")
        by = (f"the planner #{issued['n']}, reconsidering the approach"
              if "reconsider" in direction else
              f"the planner #{issued['n']}, settling a step the coder stopped"
              if mode == "blocked" else f"the planner #{issued['n']}, revising the plan")
        why = direction or str(sets.get("blocked") or "its revision")
    else:
        by = f"the acceptance tester #{issued['n']}, in {mode or 'its'} mode"
        why = str(sets.get("report") or sets.get("scope") or "its repair")
    why = " ".join(why.split())[:300]
    moved = touched(before, after)
    log = state.setdefault("contract_log", [])
    log += [{"key": k, "by": by, "reason": why} for k in moved]
    if worker == "fixer":
        items = {i["key"]: i for i in diff(state, ad)}
        kept = state.setdefault("contract_kept", [])
        kept += [{"key": k, "digest": after.get(k), "words": why,
                  "what": describe(items[k]) if k in items else put_back(k)}
                 for k in moved]


def put_back(key):
    """What a key names, put back as sealed."""
    group, _, ident = key.partition(":")
    what = {"condition": f"Condition {ident}", "file": f"Acceptance check file `{ident}`",
            "row": f"MANIFEST.md row {ident}", "na": f"MANIFEST.md Not automatable row "
                                                    f"{ident}",
            "lowered": f"`{ident}:`", "conditions-text": "The rest of PLAN.md's conditions"
            }.get(group, key)
    return f"{what} put back as sealed"


# ---------------------------------------------------------------- shown to people

def describe(i):
    """One line saying what changed, with no reason."""
    kind = i["kind"]
    if kind == EDITED:
        return ("The sealed copy in state.json was edited: the contract changes below are "
                "compared with an edited copy")
    if kind in (CONDITION_ADDED, CONDITION_CHANGED, CONDITION_REMOVED):
        verb = kind.split()[-1]
        first = (i["new"] or i["old"]).splitlines()[0]
        line = f"Condition {i['id']} {verb}: \"{first}\""
        if kind == CONDITION_CHANGED:
            line += " — " + " · ".join(f"`{h[:100]}`" for h in hunks(i["old"], i["new"], 4))
        return line
    if kind == PLAN_TEXT:
        return ("Other lines of PLAN.md's conditions changed: "
                + " · ".join(f"`{h[:100]}`" for h in hunks(i["old"], i["new"], 4)))
    if kind == LOWERED:
        return f"`{i['id']}:` lowered from {i['old']} to {i['new'] or 'nothing'}"
    if kind in FILE_KINDS:
        verb = kind.split()[-1]
        line = f"Acceptance check file {verb}: `{i['path']}`"
        if kind == FILE_MOVED:
            line += f" to `{i['to']}`"
        elif kind == FILE_ADDED:
            line += " (for " + ", ".join(i.get("conditions") or ["no condition"]) + ")"
        shown = [h for h in i.get("hunks") or [] if not h.startswith("…")][:3]
        if shown and kind != FILE_ADDED:
            more = len(i["hunks"]) - len(shown)
            line += " (" + " · ".join(f"`{h[:80]}`" for h in shown) + (
                f", {more} more" if more else "") + ")"
        return line
    if kind in (ROW_ADDED, ROW_CHANGED, ROW_REMOVED):
        verb = kind.split()[-1]
        return f"MANIFEST.md row {verb}: {i['id']} `{i['path']}` :: \"{i['name']}\""
    return f"MANIFEST.md Not automatable row {kind.split()[-1]}: {i['row']}"


def because(i):
    reasons = i.get("reasons") or []
    if not reasons:
        return " — no reason given"
    return " — " + "; ".join(f"{r['reason']} ({r['by']})" for r in reasons)


def gate_line(i):
    tail = ("" if i["kind"] == EDITED else
            ". Accept it, or answer Fix these first naming it to put it back")
    return describe(i) + ("" if i["kind"] == EDITED else because(i)) + tail


def shown(items):
    """The items a gate lists: all of them, each check file on its own line,
    so a later change to one a condition brought shows too."""
    return list(items)


def gate_items(state, ad):
    """One line per contract change now, for a gate summary."""
    return [gate_line(i) for i in shown(with_reasons(state, ad))]


def brief_text(items):
    """The reviewer's contract_changes slot: each change, its reasons, and a
    changed check file's or condition's lines; `none` when there is none."""
    lines = []
    for i in items:
        lines.append("- " + describe(i) + because(i))
        changed = i.get("hunks") or (hunks(i["old"], i["new"])
                                     if i["kind"] in (CONDITION_CHANGED, PLAN_TEXT) else [])
        lines += [f"    {h}" for h in changed]
    return "\n".join(lines) or "none"


def kept_text(state):
    """The contract_kept slot: what the user changed or put back through the
    fixer, with their words, or `none`."""
    return "\n".join(f"- {k['what']} (the user's words: {k['words']})"
                     for k in state.get("contract_kept") or []) or "none"


def excuses(row, items):
    """Whether check-tests.py's ACCEPTANCE_* row `row` is on a check file the
    diff lists: the PR description shows that change, with its reasons."""
    if not row.get("Finding", "").strip("` ").upper().startswith("ACCEPTANCE_"):
        return False
    path = row.get("Location", "").strip("` ").partition(":")[0]
    return any(i["kind"] in FILE_KINDS and path in (i["path"], i.get("to"))
               for i in items)
