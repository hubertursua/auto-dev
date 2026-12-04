"""The contract changes made after the acceptance checks are sealed, shown to
the people who judge them: found by a diff against a sealed copy, never from
what a worker says it changed, and never refused by a script. The reviewer
judges each one (templates/rubric.md, _The coder's contract changes_), and
the gates and the PR description show each one to the user, who accepts it
or has it put back.

The seal. When the acceptance checks are first committed (`commit-tests`),
state.json's `contract` keeps a copy that never changes afterwards: each
PLAN.md condition's whole block (its item line and every line under it), the
rest of the Conditions and Security/Compliance sections, the Context and
Assumptions sections, `Risk:` and `Review effort:`, every MANIFEST.md row
(Not automatable ones too), and the bytes of the files that commit brought
(the check files, and the new files MANIFEST.md lists under Other files: a
fixture, a snapshot, a helper the tester wrote), as their sha256 and their
text, decoded with replacement characters, for display. A file the repo
already had is not sealed: a build or manifest file the tester edited to
register a check (its edit shows in the tests commit, and a check that
stops running shows when the coder verifies), nor a helper a check imports.
PLAN.md's build steps (Files, Design, Build sequence, Test plan, Migrations
/ config) are not sealed either: the coder's deviations cover them. A seal
that can't read something fails (exit 2), never seals part, and its tests
commit is marked `seal`. Workers are told never to edit
state.json; the scripts keep a stamp of the copy (`contract_stamp`), which
catches an accidental edit (shown at the gates), not a worker set on forging
it.

The diff (`diff`): the files now against the sealed copy, always and only.
  - A condition added, changed (its old and new block) or removed; any other
    line of those sections; a change to Context or Assumptions; `Risk:` or
    `Review effort:` lowered.
  - A sealed file changed (its changed lines), removed, added, or moved: a
    sealed check file whose rows now name another path is compared with that
    path's text, so a rename shows the real edit. A file rows name that is
    not there is missing; a new Other file a later tests commit brought is
    added.
  - A MANIFEST.md row added, changed or removed (beside its file's own item),
    a Not automatable row added or removed.
  - The sealed copy itself edited (its stamp no longer matches).
An item put back as sealed drops out on its own: that is how a reversal works.
A file the diff needs that can't be read raises ContractError, and so does a
missing seal where one was made (a `seal` tests commit, or a stamp, with no
copy); the reader that needs it (a gate, the PR description, a brief) exits
2, never shows the change as empty. A run whose checks were committed before
the seal existed shows one item saying its changes can't be shown.

The gates and the PR description show each changed file's lines bounded;
the reviewer's brief names the whole diff, unbounded, written to
contract/diff.md each time a brief or a gate needs it, and the commit that
sealed the checks.

The reasons, each bound to the change it explains, logged in state's
`contract_log` with the item's digest when a worker's result is recorded.
The coder's: each line in that job's deviations file (and in that of a
spawn it re-spawned) for each item in the diff it matches, at the item's
digest then, whether that job changed it or not, so a reason left out is
given in a later round (a check line covers its file and that file's rows,
a moved file's rows at its new path too; a condition line its block only;
a not-automatable line its Not automatable rows; a plan line its section).
A planner's, tester's or fixer's: each item it moved (its digest differs
from the one its brief noted), from its brief, the fixer's the user's
words (with its proposal, when they approved one). An item shows the
reasons whose digest is its current one; one changed since its last
reason shows "no reason given for the latest change", the earlier ones
as history. The coder's lines, read leniently (`-`, `—` or `:` between the
parts, backticks optional):

    - check changed: `<path>` :: "<test name>" — <why>     (the name optional)
    - check added: `<path>` — <why>
    - check removed: `<path>` — <why>
    - condition added: <id> — <why>
    - condition changed: <id> — <why>
    - not automatable changed: <id> — <why>
    - plan changed: <Context | Assumptions | Conditions | Risk | Review effort> — <why>
    - check moved: `<old path>` to `<new path>` — <why>

What a fixer job changed, on the user's words, is also noted as kept
(state's `contract_kept`, with its digest then): the coder and the reviewer
are told, and an item changed again since shows so.
"""

import difflib
import hashlib
import json
import re
import subprocess
from pathlib import Path

from . import artifacts as art

CONDITION_ADDED, CONDITION_CHANGED, CONDITION_REMOVED = (
    "condition added", "condition changed", "condition removed")
PLAN_TEXT, SECTION, LOWERED = "conditions text changed", "plan section changed", "lowered"
EDITED, UNSEALED = "sealed copy edited", "contract not sealed"
FILE_CHANGED, FILE_ADDED, FILE_REMOVED, FILE_MOVED = (
    "check file changed", "check file added", "check file removed", "check file moved")
ROW_ADDED, ROW_CHANGED, ROW_REMOVED = "row added", "row changed", "row removed"
NA_ADDED, NA_REMOVED = "not automatable row added", "not automatable row removed"
FILE_MISSING = "check file missing"
FILE_KINDS = (FILE_CHANGED, FILE_ADDED, FILE_REMOVED, FILE_MOVED, FILE_MISSING)
ROW_KINDS = (ROW_ADDED, ROW_CHANGED, ROW_REMOVED)
CONDITION_KINDS = (CONDITION_ADDED, CONDITION_CHANGED, CONDITION_REMOVED)
ORDER = (UNSEALED, EDITED, CONDITION_CHANGED, CONDITION_ADDED, CONDITION_REMOVED,
         PLAN_TEXT, SECTION, LOWERED, FILE_CHANGED, FILE_MOVED, FILE_REMOVED, FILE_MISSING,
         FILE_ADDED,
         ROW_CHANGED, ROW_ADDED, ROW_REMOVED, NA_ADDED, NA_REMOVED)
SECTIONS = ("Conditions", "Security/Compliance criteria")
PLAN_SECTIONS = ("Context", "Assumptions")
OTHER_FILES = "Other files"
# The Base run a check added during the build has in MANIFEST.md: it never ran
# on the code before the change, which did not have it.
ADDED_BASE = "not run (added during the build)"
CHECK_CELL = "Check (path :: test name)"
RISK_ORDER = {"standard": 0, "high": 1}
EFFORT_ORDER = {"high": 0, "xhigh": 1}
HUNK_LINES = 12  # changed lines a gate or the PR description shows of one file
WIDTH = 160  # characters a gate or the PR description shows of one changed line
DIFF_FILE = Path("contract") / "diff.md"
LINE_RE = re.compile(r"^\s*[-*]\s+(check|condition|not\s+automatable|plan)\s+"
                     r"(changed|added|removed|moved|lowered)\b\s*[:—–-]*\s*(.*)$",
                     re.IGNORECASE)
SEPARATOR_RE = re.compile(r"^\s*(?:—|–|--|-|:)\s*")
PLAN_ID_RE = re.compile(r"^`?(context|assumptions|risk|review\s+effort|conditions)`?:?",
                        re.IGNORECASE)


class ContractError(Exception):
    """A file the diff needs can't be read, or the seal is missing."""


# ---------------------------------------------------------------- the reasons

def is_line(line):
    return bool(LINE_RE.match(line))


def parse_line(line):
    """One deviation line as a contract reason, or None when it is another
    kind (`- step <n>:`): {kind, noun, path, name, id, reason, line}."""
    match = LINE_RE.match(line)
    if not match:
        return None
    noun, verb, rest = (" ".join(match.group(1).lower().split()), match.group(2).lower(),
                        match.group(3).strip())
    item = {"kind": f"{noun} {verb}", "noun": noun, "path": None, "to": None, "name": "",
            "id": None, "reason": "", "line": line.strip()}
    if noun == "check":
        if rest.startswith("`"):
            path, _, rest = rest[1:].partition("`")
        else:
            found = re.match(r"(\S+?)(?=\s|::|$)", rest)
            path, rest = (found.group(1), rest[found.end():]) if found else ("", "")
        item["path"] = path.strip() or None
        rest = rest.strip()
        to = re.match(r"to\s+`([^`]+)`", rest)
        if to:  # - check moved: `old` to `new` — <why>
            item["to"], rest = to.group(1).strip(), rest[to.end():].strip()
        if rest.startswith("::"):
            rest = rest[2:].strip()
            if rest.startswith('"'):
                name, _, rest = rest[1:].partition('"')
            else:
                found = re.search(r"\s+(?:—|–|--|-|:)\s*", rest)
                name, rest = (rest[:found.start()], rest[found.start():]) if found \
                    else (rest, "")
            item["name"] = name.strip()
    elif noun == "plan":
        found = PLAN_ID_RE.match(rest)
        item["id"] = " ".join(found.group(1).split()).lower() if found else None
        rest = rest[found.end():] if found else rest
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
        if item["noun"] == "condition" and ids is not None and \
                item["id"] not in ids and item["kind"] != "condition removed":
            out.append(f"`{item['line']}`: PLAN.md has no condition {item['id']}")
    return out


def matches(line, i, moves=None):
    """Whether coder line `line` gives the reason for item `i`: a check line
    its file and the file's rows (a moved file's old path the rows at its
    new one too: `moves`, {new path: old path}), a condition line its block,
    a not-automatable line its Not automatable rows, a plan line its section
    or tier."""
    noun, kind = line["noun"], i["kind"]
    if noun == "check":
        paths = {p for p in (line["path"], line.get("to")) if p}
        mine = {i.get("path"), i.get("to"), (moves or {}).get(i.get("path"))}
        return bool(paths & mine) and (kind in FILE_KINDS or kind in ROW_KINDS)
    if noun == "condition":
        return kind in CONDITION_KINDS and line["id"] == i.get("id")
    if noun == "not automatable":
        return kind in (NA_ADDED, NA_REMOVED) and line["id"] == i.get("id")
    return kind in (PLAN_TEXT, SECTION, LOWERED) and \
        bool(line["id"]) and line["id"] == str(i.get("id") or "").lower()


# ---------------------------------------------------------------- reading

def plan_parts(ad):
    """(PLAN.md's text, {id: the condition's whole block}, the rest of the
    Conditions and Security/Compliance sections, {Context, Assumptions: their
    text}), or ContractError."""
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
    sections = {name: (art.find_section(text, name) or "").strip() for name in PLAN_SECTIONS}
    return (text, {cid: "\n".join(lines).strip() for cid, lines in blocks.items()},
            "\n".join(ln for ln in rest if ln.strip()), sections)


def manifest(ad):
    """(check rows, Not automatable rows) of MANIFEST.md, each cell's
    whitespace evened; ContractError when it can't be read."""
    try:
        found, na = art.manifest(Path(ad) / "acceptance" / "MANIFEST.md")
    except art.ArtifactError as exc:
        raise ContractError(f"acceptance/MANIFEST.md can't be read: {exc}") from None
    rows = [{k: " ".join(str(v).split()) for k, v in r.items()} for r in found]
    return rows, sorted(" | ".join(" ".join(str(v).split()) for v in r.values()) for r in na)


def other_files(ad):
    """The paths MANIFEST.md lists under `## Other files`: the files the
    tester wrote or edited for its checks besides the check files ([] when
    there is no such section, or it reads `None.`)."""
    try:
        body = art.find_section(art.read(Path(ad) / "acceptance" / "MANIFEST.md"),
                                OTHER_FILES) or ""
    except art.ArtifactError:
        return []
    return sorted({m.group(1).strip() for m in re.finditer(r"^\s*[-*]\s+`([^`]+)`", body,
                                                            re.MULTILINE)})


def row_key(row):
    """(condition id, path, test name) of a MANIFEST.md row."""
    cell = row.get(CHECK_CELL, "")
    path = art.check_path(cell) or ""
    name = cell.split("::", 1)[-1].strip().strip('"').strip() if "::" in cell else ""
    return art.condition_id(row.get("#", "")), path, name


def read_bytes(wt, path):
    """A file's bytes, None when it is gone; ContractError when it can't be
    read (a folder, no permission)."""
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
    text, blocks, rest, sections = plan_parts(ad)
    rows, na = manifest(ad)
    files, base = {}, state.get("base") or ""  # the commit before the checks
    checks = {row_key(r)[1] for r in rows if row_key(r)[1]}
    for path in sorted(checks | set(other_files(ad))):
        if path not in checks and in_commit(state["worktree"], base, path):
            continue  # the repo's own file, edited to register a check: not sealed
        data = read_bytes(state["worktree"], path)
        if data is None:
            raise ContractError(f"{path}, a file MANIFEST.md names, is not in the worktree")
        files[path] = {"sha": sha(data), "text": as_text(data)}
    state["contract"] = {"conditions": blocks, "rest": rest, "sections": sections,
                         "risk": art.risk(text), "effort": art.review_effort(text),
                         "rows": rows, "na": na, "files": files}
    state["contract_stamp"] = stamp_of(state["contract"])


def in_commit(wt, commit, path):
    """Whether `path` is in commit `commit` (False with no commit)."""
    if not commit:
        return False
    return subprocess.run(["git", "-C", str(wt), "cat-file", "-e", f"{commit}:{path}"],
                          capture_output=True, check=False).returncode == 0


def stamp_of(copy):
    return hashlib.sha256(json.dumps(copy, sort_keys=True).encode()).hexdigest()


def sealed_conditions(state):
    """The condition ids of the sealed copy, or None before the seal."""
    copy = state.get("contract")
    return None if copy is None else set(copy.get("conditions") or {})


def seal_commit(state):
    """The tests commit the seal was made with, or None."""
    return next((c["sha"] for c in state.get("tests_commits") or [] if c.get("seal")), None)


def is_added(row):
    """Whether MANIFEST.md row `row` says it is a check added during the build."""
    return row.get("Base run", "").strip().lower().startswith(ADDED_BASE)


# ---------------------------------------------------------------- the diff

def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def changed_lines(old, new):
    return [ln for ln in difflib.unified_diff((old or "").splitlines(),
                                              (new or "").splitlines(), lineterm="", n=0)
            if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]


def hunks(old, new, limit=HUNK_LINES):
    """(the changed lines from `old` to `new`, at most `limit`; how many more
    there are). A change its lines can't show says what it is."""
    out = changed_lines(old, new)
    if not out and old != new:
        old, new = old or "", new or ""
        lf_old, lf_new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
        if lf_old == lf_new:
            out = ["(only its line endings changed)"]
        elif old.rstrip("\r\n") == new.rstrip("\r\n"):
            out = ["(only the newline at its end changed)"]
        elif lf_old.rstrip("\n") == lf_new.rstrip("\n"):
            out = ["(only its line endings and the newline at its end changed)"]
        else:
            out = ["(its bytes changed in a way its lines don't show)"]
    return out[:limit], max(len(out) - limit, 0)


def item(kind, key, **fields):
    return {"kind": kind, "key": key, **fields}


def diff(state, ad):
    """Every way the files now differ from the sealed copy, in the order the
    gates list them: [{kind, key, …, digest}]. [] before the seal.
    ContractError when a file it needs can't be read, or the seal is missing
    where one was made."""
    copy = state.get("contract")
    if not copy:
        if state.get("contract_stamp") or seal_commit(state):
            raise ContractError("state.json has lost its sealed copy of the contract "
                                "(`contract`): the changes can't be shown")
        if state.get("tests_commits"):
            return [{**item(UNSEALED, "unsealed"), "digest": "unsealed"}]
        return []
    wt = state["worktree"]
    items = []
    if stamp_of(copy) != state.get("contract_stamp"):
        items.append(item(EDITED, "edited"))
    text, blocks, rest, sections = plan_parts(ad)
    old_blocks = copy.get("conditions") or {}
    for cid in sorted(set(blocks) | set(old_blocks), key=sort_key):
        old, new = old_blocks.get(cid), blocks.get(cid)
        kind = (CONDITION_ADDED if old is None else CONDITION_REMOVED if new is None
                else CONDITION_CHANGED if old != new else None)
        if kind:
            items.append(item(kind, f"condition:{cid}", id=cid, old=old or "", new=new or ""))
    if rest != copy.get("rest", ""):
        items.append(item(PLAN_TEXT, "conditions-text", id="Conditions",
                          old=copy.get("rest", ""), new=rest))
    for name in PLAN_SECTIONS:
        old = (copy.get("sections") or {}).get(name, "")
        if "sections" in copy and sections[name] != old:
            items.append(item(SECTION, f"section:{name}", id=name, old=old,
                              new=sections[name]))
    for name, now, old, order in (("Risk", art.risk(text), copy.get("risk"), RISK_ORDER),
                                  ("Review effort", art.review_effort(text),
                                   copy.get("effort"), EFFORT_ORDER)):
        if old in order and order.get(now, -1) < order[old]:
            items.append(item(LOWERED, f"lowered:{name}", id=name, old=old, new=now or ""))
    rows, na = manifest(ad)
    sealed_by = seal_commit(state)
    items += file_items(wt, copy, rows, ad, f"{sealed_by}^" if sealed_by else None)
    old_rows = {row_key(r): r for r in copy.get("rows") or []}
    now_rows = {row_key(r): r for r in rows}
    for key in sorted(set(old_rows) | set(now_rows)):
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


def file_items(wt, copy, rows, ad=None, base=None):
    sealed = copy.get("files") or {}
    sealed_checks = {row_key(r)[1] for r in copy.get("rows") or [] if row_key(r)[1]}
    old_rows = copy.get("rows") or []
    named = {row_key(r)[1] for r in rows if row_key(r)[1]}
    now = {p: read_bytes(wt, p) for p in sorted(set(sealed) | named)}
    items, targets = [], set()
    for path, kept in sealed.items():
        data = now[path]
        gone = data is None or (path in sealed_checks and path not in named)
        if gone and path in sealed_checks:
            mine = {(row_key(r)[0], row_key(r)[2]) for r in old_rows if row_key(r)[1] == path}
            to = next((q for q in sorted(named - set(sealed) - targets)
                       if mine & {(row_key(r)[0], row_key(r)[2]) for r in rows
                                  if row_key(r)[1] == q} and now[q] is not None), None)
            if to is not None:
                targets.add(to)
                items.append(item(FILE_MOVED, f"file:{path}", path=path, to=to,
                                  sha=sha(now[to]), old_text=kept["text"],
                                  new_text=as_text(now[to])))
                continue
        if gone:
            items.append(item(FILE_REMOVED, f"file:{path}", path=path, sha=None,
                              old_text=kept["text"], new_text=""))
        elif sha(data) != kept["sha"]:
            items.append(item(FILE_CHANGED, f"file:{path}", path=path, sha=sha(data),
                              old_text=kept["text"], new_text=as_text(data)))
    for path in sorted(named - set(sealed) - targets):
        data = now[path]
        conditions = sorted({row_key(r)[0] for r in rows if row_key(r)[1] == path})
        items.append(item(FILE_ADDED if data is not None else FILE_MISSING, f"file:{path}",
                          path=path, conditions=conditions,
                          sha=sha(data) if data is not None else None, old_text="",
                          new_text=as_text(data) if data is not None else ""))
    # An Other file a later tests commit (a repair, the fixer) brought: a new
    # sealed file, unless it is the repo's own, edited to register a check.
    for path in sorted(set(other_files(ad) if ad else []) - set(sealed) - named):
        data = read_bytes(wt, path)
        if data is None or in_commit(wt, base, path):
            continue
        items.append(item(FILE_ADDED, f"file:{path}", path=path, conditions=[],
                          sha=sha(data), old_text="", new_text=as_text(data)))
    for i in items:
        i["check"] = i["path"] in sealed_checks or i["path"] in named
        i["hunks"], i["hidden"] = hunks(i["old_text"], i["new_text"])
        if not i["hunks"] and i["kind"] == FILE_CHANGED:
            # Other bytes, the same text: only decoding them can hide a change.
            i["hunks"] = [("(its bytes changed where the text shown has replacement "
                          "characters)")]
    return items


def sort_key(cid):
    return (art.is_security(cid), int(re.sub(r"\D", "", cid) or 0))


def digests(state, ad):
    """{key: digest} of the diff now, or None when it can't be read: what a
    brief notes, so its result is credited with the items it moved."""
    try:
        return {i["key"]: i["digest"] for i in diff(state, ad)}
    except ContractError:
        return None


def touched(before, after):
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


# ---------------------------------------------------------------- who and why

def with_reasons(state, ad):
    """The diff, each item with `reasons` (those given for it as it is now:
    [{by, reason}]), `history` (those given for an earlier change to it), and
    `again` (the user put it back or changed it through the fixer, and it has
    changed since)."""
    logged = state.get("contract_log") or []
    kept = state.get("contract_kept") or []
    out = []
    for i in diff(state, ad):
        mine = [e for e in logged if e["key"] == i["key"]]
        now = [{"by": e["by"], "reason": e["reason"]} for e in mine
               if e.get("digest") == i["digest"]]
        before = [{"by": e["by"], "reason": e["reason"]} for e in mine
                  if e.get("digest") != i["digest"]]
        settled = [k for k in kept if k["key"] == i["key"]]
        again = bool(settled) and settled[-1].get("digest") != i["digest"]
        out.append({**i, "reasons": unique(now), "history": unique(before), "again": again})
    return out


def unique(reasons):
    seen, out = set(), []
    for r in reasons:
        if (r["by"], r["reason"]) not in seen:
            seen.add((r["by"], r["reason"]))
            out.append(r)
    return out


def spawns(state, worker, issued):
    """The job numbers behind one result: its own, then each it re-spawned
    (a refused or capped spawn whose work it carries on), newest first."""
    out, entry = [], issued
    while entry and entry.get("n") is not None and entry["n"] not in out:
        out.append(entry["n"])
        if entry.get("retry") is None:
            break
        entry = next((b for b in state.get("briefs") or []
                      if b["worker"] == worker and b["n"] == entry["retry"]), None)
    return out


def note_job(state, ad, worker, issued, data):
    """After a coder, planner, tester or fixer result: log who changed what,
    and why, at the item's digest now. The coder's reason lines (in its
    deviations file, and those of a spawn it re-spawned) are logged for each
    item in the diff they match, moved by this job or not: a correction that
    only adds a missing reason gives it. The others' for each item the job
    moved; a fixer's, on the user's words, is kept too."""
    before = issued.get("contract_before")
    if before is None or not state.get("contract"):
        return
    after = digests(state, ad)
    if after is None:
        return
    sets = issued.get("sets") or {}
    mode = issued.get("mode")
    n = issued.get("n")
    if worker == "fixer" and (data.get("status") != "ok" or data.get("next") != "FIXED"):
        return  # what it changed is put back
    log = state.setdefault("contract_log", [])
    if worker == "coder":
        listed = diff(state, ad)
        moves = {i["to"]: i["path"] for i in listed if i["kind"] == FILE_MOVED}
        for k in spawns(state, worker, issued):
            lines = [ln for ln in parse(Path(ad) / "deviations" / f"coder-{k}.md")
                     if ln["reason"]]
            for i in listed:
                found = [ln["reason"] for ln in lines if matches(ln, i, moves)]
                entry = {"key": i["key"], "digest": i["digest"], "by": f"coder #{k}",
                         "reason": "; ".join(found)}
                if found and entry not in log:
                    log.append(entry)
        return
    moved = touched(before, after)
    if not moved:
        return
    items = {i["key"]: i for i in diff(state, ad)}
    if worker == "fixer":
        by = f"the fixer #{n}, on the user's words"
        why = str(sets.get("instruction") or "the user's instruction").splitlines()[0]
        first = issued.get("artifacts_n", n)  # a retry carries on its first's fix
        fix = next((o for o in state.get("overrides") or []
                    if o.get("choice") == "fix" and o.get("job") == ["fixer", first]), {})
        if fix.get("proposal"):  # NEEDS_CONSENT, then the user approved it
            by = f"the fixer #{n}, on the user's approval of its proposal"
            why = f"{why}; the proposal they approved: {fix['proposal']}"
    elif worker == "planner":
        direction = str(sets.get("direction") or "")
        by = (f"the planner #{n}, reconsidering the approach" if "reconsider" in direction
              else f"the planner #{n}, settling a step the coder stopped"
              if mode == "blocked" else f"the planner #{n}, revising the plan")
        why = direction or str(sets.get("blocked") or "its revision")
    else:
        by = f"the acceptance tester #{n}, in {mode or 'its'} mode"
        why = str(sets.get("report") or sets.get("scope") or "its repair")
    why = " ".join(why.split())[:600 if worker == "fixer" else 300]
    log += [{"key": k, "digest": after.get(k), "by": by, "reason": why} for k in moved]
    if worker == "fixer":
        kept = state.setdefault("contract_kept", [])
        kept += [{"key": k, "digest": after.get(k), "words": why,
                  "what": describe(items[k]) if k in items else put_back(k)}
                 for k in moved]


def put_back(key):
    """What a key names, put back as sealed."""
    group, _, ident = key.partition(":")
    what = {"condition": f"Condition {ident}", "file": f"Acceptance check file `{ident}`",
            "row": f"MANIFEST.md row {ident}",
            "na": f"MANIFEST.md Not automatable row {ident}", "lowered": f"`{ident}:`",
            "section": f"PLAN.md's {ident}",
            "conditions-text": "The rest of PLAN.md's conditions"}.get(group, key)
    return f"{what} put back as sealed"


# ---------------------------------------------------------------- shown to people

def lines_note(changed, hidden, width=100):
    """A few changed lines inline, and how many more there are."""
    shown = changed[:3]
    more = len(changed) - len(shown) + hidden
    return " · ".join(f"`{cut(h, width)}`" for h in shown) + (f", {more} more" if more else "")


def describe(i):
    """One line saying what changed, with no reason."""
    kind = i["kind"]
    if kind == UNSEALED:
        return ("This run's checks were committed before auto-dev sealed the contract: "
                "the changes to its conditions and checks can't be shown")
    if kind == EDITED:
        return ("The sealed copy in state.json was edited: the contract changes below are "
                "compared with an edited copy")
    if kind in CONDITION_KINDS:
        first = cut((i["new"] or i["old"]).splitlines()[0], 100)
        line = f"Condition {i['id']} {kind.split()[-1]}: \"{first}\""
        if kind == CONDITION_CHANGED:
            line += " — " + lines_note(*hunks(i["old"], i["new"], 4))
        return line
    if kind == PLAN_TEXT:
        return "Other lines of PLAN.md's conditions changed: " + lines_note(
            *hunks(i["old"], i["new"], 4))
    if kind == SECTION:
        return f"PLAN.md's {i['id']} changed: " + lines_note(*hunks(i["old"], i["new"], 4))
    if kind == LOWERED:
        return f"`{i['id']}:` lowered from {i['old']} to {i['new'] or 'nothing'}"
    if kind in FILE_KINDS:
        what = "Acceptance check file" if i.get("check", True) else "Sealed file"
        line = f"{what} {kind.split()[-1]}: `{i['path']}`"
        if kind == FILE_MOVED:
            line += f" to `{i['to']}`"
        elif kind == FILE_MISSING:
            line += (" (MANIFEST.md rows name it for "
                     + ", ".join(i.get("conditions") or ["no condition"])
                     + ", and it is not in the worktree)")
        elif kind == FILE_ADDED and i.get("check", True):
            line += " (for " + ", ".join(i.get("conditions") or ["no condition"]) + ")"
        if i.get("hunks") and kind != FILE_ADDED:
            line += " (" + lines_note(i["hunks"], i.get("hidden", 0), 80) + ")"
        return line
    if kind in ROW_KINDS:
        return (f"MANIFEST.md row {kind.split()[-1]}: {i['id']} `{i['path']}` :: "
                f"\"{cut(i['name'], 100)}\"")
    return f"MANIFEST.md Not automatable row {kind.split()[-1]}: {cut(i['row'], WIDTH)}"


def cut(line, width=WIDTH):
    """One line shown at most `width` characters wide: the whole is in
    contract/diff.md."""
    return line if len(line) <= width else line[:width - 1] + "…"


def because(i):
    if i["kind"] in (EDITED, UNSEALED):
        return ""
    out = ""
    if i.get("again"):
        out += " — changed again after the user put it back or changed it"
    reasons = i.get("reasons") or []
    if reasons:
        return out + " — " + said(reasons)
    history = i.get("history") or []
    if history:
        return out + " — no reason given for the latest change (earlier: " + said(
            history) + ")"
    return out + " — no reason given"


def said(reasons):
    return "; ".join(f"{cut(r['reason'], 300)} ({r['by']})" for r in reasons)


def gate_line(i):
    tail = ("" if i["kind"] in (EDITED, UNSEALED) else
            ". Accept it, or answer Fix these first naming it to put it back")
    return describe(i) + because(i) + tail


def gate_items(state, ad):
    """One line per contract change now, for a gate summary."""
    return [gate_line(i) for i in with_reasons(state, ad)]


def bounded(i):
    """(the lines of item `i` a gate shows, each cut to WIDTH, how many more
    there are)."""
    if "hunks" in i:
        shown, hidden = i["hunks"], i.get("hidden", 0)
    elif isinstance(i.get("old"), str):
        shown, hidden = hunks(i["old"], i["new"])
    else:
        shown, hidden = [], 0
    return [cut(h) for h in shown], hidden


def brief_text(items, path=None):
    """The reviewer's contract_changes slot: each change with its reasons and
    a bounded view of its lines, and where the whole diff is; `none` when
    there is none."""
    lines = []
    for i in items:
        lines.append("- " + describe(i) + because(i))
        shown, hidden = bounded(i)
        lines += [f"    {h}" for h in shown]
        if hidden:
            lines.append(f"    … {hidden} more changed lines")
    if lines and path:
        lines.append(f"Every line of it, unbounded: {path}")
    return "\n".join(lines) or "none"


def full_diff(items):
    """Every contract change in full, as Markdown with unified-diff hunks:
    contract/diff.md, which the reviewer reads whole."""
    out = ["# Contract changes since the seal", ""]
    if not items:
        out.append("None.")
    for i in items:
        out += [f"## {describe(i)}{because(i)}", ""]
        if "old_text" in i:
            old, new, a, b = (i["old_text"], i["new_text"], i["path"],
                              i.get("to") or i["path"])
        elif isinstance(i.get("old"), str):
            old, new, a, b = i["old"], i["new"], "sealed", "now"
        elif i["kind"] in ROW_KINDS:
            old = json.dumps(i["old"], sort_keys=True, indent=1) if i.get("old") else ""
            new = json.dumps(i["new"], sort_keys=True, indent=1) if i.get("new") else ""
            a = b = "MANIFEST.md"
        elif "row" in i:
            old, new = (i["row"], "") if i["kind"] == NA_REMOVED else ("", i["row"])
            a = b = "MANIFEST.md"
        else:
            continue
        body = list(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                         f"a/{a}", f"b/{b}", lineterm=""))
        if not body and old != new:
            body = hunks(old, new)[0]
        out += ["```diff", *body, "```", ""]
    return "\n".join(out) + "\n"


def write_full_diff(ad, items):
    """Write contract/diff.md; its path."""
    path = Path(ad) / DIFF_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(full_diff(items), encoding="utf-8")
    return path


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
