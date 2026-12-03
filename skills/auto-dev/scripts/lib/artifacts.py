"""Read the pipeline's strict Markdown artifacts.

The templates are in templates/. These readers are lenient about
whitespace and strict about structure: a missing heading, table or column is an
ArtifactError naming the file and what is wrong, so a worker can be re-spawned
to fix it rather than a script guessing.
"""

import re
from pathlib import Path


class ArtifactError(Exception):
    """An artifact doesn't follow its template; the message says where."""


SEPARATOR_RE = re.compile(r"^\|?[\s:|-]+\|?$")
# `P1.` and `PS1.` items under PLAN.md's Conditions / Security sections. A plan
# written before 5.3 numbered them `1.` and `S1.`: condition_id reads those too.
SPEC_ITEM_RE = re.compile(r"^((?:PS|P|S)?\d+)\.\s+(.*)$", re.IGNORECASE)
# A condition's ID in any form a run has written: `P3` and `PS1` (5.3 on), the
# `3` and `S1` of an earlier plan or table, and the `C3` and `CS1` of an earlier
# evidence file name.
CONDITION_ID_RE = re.compile(r"(PS|P|CS|C|S)?(\d+)", re.IGNORECASE)
# The pattern a regex embeds to find a condition's ID in a line of prose.
CONDITION_ID_PATTERN = r"(?:PS|P|CS|C|S)?\d+"


def condition_id(text):
    """`text` as a condition's ID: `P<n>` for a condition, `PS<n>` for a
    security criterion (the codes in references/tables.md, _Codes_). An earlier
    run's `3`, `C3`, `S1` or `CS1` reads as `P3` or `PS1`; anything else comes
    back stripped and unchanged."""
    text = (text or "").strip().strip("`")
    match = CONDITION_ID_RE.fullmatch(text)
    if not match:
        return text
    prefix = (match.group(1) or "").upper()
    return ("PS" if prefix in ("PS", "CS", "S") else "P") + str(int(match.group(2)))


# The folders where a run keeps one file per condition, named by its code.
CONDITION_FOLDERS = ("acceptance/base-run", "held-back/base-run", "evidence",
                     "evidence/old-code")
LEGACY_FILE_RE = re.compile(r"C(S?)(\d+)(\.txt)")


def rename_legacy_files(ad):
    """Rename a run's condition files from their pre-5.3 names to their codes,
    once: `C3.txt` → `P3.txt`, `CS1.txt` → `PS1.txt`, in CONDITION_FOLDERS. A
    worker told to add to `<code>.txt` then finds the file it ran before. A
    file whose new name is taken is left as it is. The running-app folders
    (evidence/running/C3/) keep their names: the transcript records the paths
    in them; condition_path finds them. Returns the names renamed."""
    renamed = []
    for rel in CONDITION_FOLDERS:
        folder = Path(ad) / rel
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            match = LEGACY_FILE_RE.fullmatch(path.name)
            if not match or not path.is_file():
                continue
            new = path.with_name(f"P{match.group(1)}{int(match.group(2))}{match.group(3)}")
            if not new.exists():
                path.rename(new)
                renamed.append(f"{rel}/{path.name} → {new.name}")
    return renamed


def is_security(cid):
    """Whether condition `cid` is a security/compliance criterion (`PS<n>`)."""
    return condition_id(cid).startswith("PS")


def condition_path(folder, cid, suffix=""):
    """`folder/<cid><suffix>`, where a condition's file or folder is kept
    (evidence/P3.txt, base-run/PS1.txt, evidence/running/P3/). A run started
    before 5.3 named it `C3`/`CS1`: that one is returned when it exists and the
    new one doesn't, so the run can be resumed (rename_legacy_files renames the
    files once; a running-app folder keeps its old name)."""
    cid = condition_id(cid)
    path = Path(folder) / f"{cid}{suffix}"
    legacy = Path(folder) / f"C{cid[1:]}{suffix}"
    return legacy if not path.exists() and legacy.exists() else path


def condition_files(folder, suffix=".txt"):
    """The files in `folder` named for a condition, sorted: `P3.txt` and
    `PS1.txt`, and a run's from before 5.3, `C3.txt` and `CS1.txt`."""
    return sorted(p for p in Path(folder).glob(f"*{suffix}")
                  if re.fullmatch(r"(?:PS|P|CS|C)\d+", p.name[:-len(suffix)]))
SUB_LINE_RE = re.compile(r"^\s+-\s+(Example|Edge|Verify by):\s*(.*)$", re.IGNORECASE)
LEVELS = ("unit", "integration", "end-to-end")


def read(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ArtifactError(f"{path} does not exist") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise ArtifactError(f"cannot read {path}: {exc}") from None


def sections(text, level="##"):
    """{heading text: body} for each `## heading` (level given)."""
    out, current, body = {}, None, []
    prefix = level + " "
    for line in text.splitlines():
        if line.startswith(prefix) and not line.startswith(prefix + "#"):
            if current is not None:
                out[current] = "\n".join(body)
            current, body = line[len(prefix):].strip(), []
        elif current is not None:
            body.append(line)
    if current is not None:
        out[current] = "\n".join(body)
    return out


def find_section(text, name, level="##"):
    """The body of the first section whose heading starts with `name`, or None."""
    for heading, body in sections(text, level).items():
        if heading.lower().startswith(name.lower()):
            return body
    return None


def split_cells(line):
    """A table row's cells, split on each `|` that is neither escaped (`\\|`) nor
    inside a backtick code span; `\\|` reads as `|`. A backtick run with no
    closing run of the same length is plain text."""
    line = line.strip()
    cells, cell, i = [], [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and line[i + 1:i + 2] == "|":
            cell.append("|")
            i += 2
        elif ch == "`":
            run = len(line[i:]) - len(line[i:].lstrip("`"))
            ticks = "`" * run
            close = re.search(rf"(?<!`){ticks}(?!`)", line[i + run:])
            if close is None:
                cell.append(ticks)
                i += run
                continue
            end = i + run + close.end()
            cell.append(line[i:end].replace("\\|", "|"))
            i = end
        elif ch == "|":
            cells.append("".join(cell))
            cell, i = [], i + 1
        else:
            cell.append(ch)
            i += 1
    cells.append("".join(cell))
    if cells and not cells[0].strip() and line.startswith("|"):
        cells = cells[1:]
    if len(cells) > 1 and not cells[-1].strip() and line.endswith("|"):
        cells = cells[:-1]
    return [c.strip() for c in cells]


def split_row(line, width=0):
    cells = split_cells(line)
    if width and len(cells) > width:  # a stray `|` in the last column
        cells = cells[:width - 1] + [" | ".join(cells[width - 1:])]
    return cells


# The table columns that hold a condition's ID (MANIFEST.md, SPEC_EVAL.md,
# HELD_BACK.md; SPEC_EVAL.md's mutants and PLAN.md's test plan name it under
# Condition, where MANIFEST.md has the condition's words instead).
ID_COLUMNS = {"#", "Condition"}


def tables(body):
    """Every Markdown table in `body`, as (header, [row dicts])."""
    found, lines, i = [], body.splitlines(), 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|") and i + 1 < len(lines) \
                and SEPARATOR_RE.match(lines[i + 1].strip()):
            header = split_row(lines[i])
            rows, i = [], i + 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = split_row(lines[i], len(header))
                cells += [""] * (len(header) - len(cells))
                row = dict(zip(header, cells))
                # An earlier run's `3` is `P3`, and its `3 (Edge)` is `P3 (Edge)`.
                if "#" in row:
                    head, *rest = row["#"].split(None, 1) or [""]
                    if CONDITION_ID_RE.fullmatch(head.strip("`")):
                        row["#"] = " ".join([condition_id(head), *rest])
                for col in ID_COLUMNS & row.keys():  # a cell that is an ID alone
                    if CONDITION_ID_RE.fullmatch(row[col].strip().strip("`")):
                        row[col] = condition_id(row[col])
                rows.append(row)
                i += 1
            found.append((header, rows))
        else:
            i += 1
    return found


def first_table(body, needed, where):
    for header, rows in tables(body or ""):
        if all(col in header for col in needed):
            return header, rows
    raise ArtifactError(f"{where}: no table with columns {', '.join(needed)}")


def spec_conditions(path):
    """PLAN.md's conditions and criteria: [{id, text, example, edge, verify}]."""
    text = read(path)
    items = []
    for name in ("Conditions", "Security/Compliance criteria"):
        body = find_section(text, name)
        if body is None:
            if name == "Conditions":
                raise ArtifactError(f"{path}: no `## Conditions` section")
            continue
        current = None
        for line in body.splitlines():
            match = SPEC_ITEM_RE.match(line)
            if match:
                current = {"id": condition_id(match.group(1)),
                           "text": match.group(2).strip(),
                           "example": "", "edge": "", "verify": ""}
                items.append(current)
                continue
            sub = SUB_LINE_RE.match(line)
            if sub and current is not None:
                key = {"example": "example", "edge": "edge",
                       "verify by": "verify"}[sub.group(1).lower()]
                current[key] = sub.group(2).strip()
    if not items:
        raise ArtifactError(f"{path}: no numbered conditions under `## Conditions`")
    return items


LEVEL_RE = re.compile(r"\b(end-to-end|e2e|integration|unit)", re.IGNORECASE)


def level_of(text):
    """The first test level named in `text`, or None (manual, unknown)."""
    match = LEVEL_RE.search(text)
    if not match:
        return None
    word = match.group(1).lower()
    return "end-to-end" if word == "e2e" else word


# SPEC_EVAL.md's Level column: the level a condition was actually verified at,
# lowest first. `none` is "nothing was run for it". `running system` is the
# verifier's running-system pass: the app was started by `autodev.py app` and
# the condition exercised through it, which the checker confirms from that
# script's transcript (cmd_work.level_problems).
NO_LEVEL = "none"
RUNNING_LEVEL = "running system"
VERIFIED_LEVELS = (NO_LEVEL,) + LEVELS + (RUNNING_LEVEL,)
# What a Level cell says when the level is below what the condition asks; a
# reason follows it. Never inferred: a cell without it claims the level it names.
NOT_RUNNING = "not verified against the running system"
VERIFIED_LEVEL_RE = re.compile(r"^[`*_\s]*(none|unit|integration|end-to-end|e2e|"
                               r"running[\s-]+system)(?![a-z0-9])", re.IGNORECASE)
NOT_RUNNING_RE = re.compile(re.escape(NOT_RUNNING) + r"[*_`\s]*[:—–-]?\s*(.*)$",
                            re.IGNORECASE)
# A cell that says the running system was observed: the same words without
# the `not`. Only a `running system` row may say it.
RUNNING_CLAIM_RE = re.compile(r"(\bnot[\W_]+)?\bverified\s+against\s+the\s+running\s+system",
                              re.IGNORECASE)
MANUAL_RE = re.compile(r"^[\W_]*manual(?![a-z0-9])", re.IGNORECASE)


def verified_level(cell):
    """A SPEC_EVAL.md Level cell, `<level>` or `<level> — not verified against
    the running system: <reason>`: {level: one of VERIFIED_LEVELS, or None when
    the cell starts with none of them (`—`, empty, another word; `e2e` reads
    as end-to-end, as level_of reads it), not_verified: whether it says so,
    reason: the text after that, claims_running: whether it says the running
    system was verified, without the `not`}."""
    cell = (cell or "").strip()
    match = VERIFIED_LEVEL_RE.match(cell)
    word = match.group(1).lower() if match else None
    if word and word.startswith("running"):
        word = RUNNING_LEVEL
    said = NOT_RUNNING_RE.search(cell)
    return {"level": "end-to-end" if word == "e2e" else word,
            "not_verified": bool(said),
            "reason": said.group(1).strip(" .*_`") if said else "",
            "claims_running": any(not m.group(1) for m in RUNNING_CLAIM_RE.finditer(cell))}


def asked_level(verify):
    """The level a condition's Verify by line asks for, or None when it asks
    for none: `manual — <why>` (whatever level its reason mentions), or a line
    that names no level."""
    return None if MANUAL_RE.match(verify or "") else level_of(verify or "")


def level_rank(level):
    """Where a level stands among VERIFIED_LEVELS (`none` lowest), to compare two."""
    return VERIFIED_LEVELS.index(level)


def checks_level(rows, cid):
    """The lowest Level among condition `cid`'s checks in MANIFEST.md's rows:
    (level, that check's Level cell), or (None, "") when it has no check or no
    cell names a level."""
    found = [(level_of(r.get("Level", "")), r.get("Level", "").strip())
             for r in rows if r["#"].strip() == cid]
    found = [(level, cell) for level, cell in found if level]
    return min(found, key=lambda f: level_rank(f[0])) if found else (None, "")


def manifest(path):
    """MANIFEST.md: (check rows, not-automatable rows)."""
    return manifest_text(read(path), path)


def manifest_text(text, path="MANIFEST.md"):
    """MANIFEST.md's text: (check rows, not-automatable rows)."""
    _, rows = first_table(text.split("## Not automatable")[0],
                          ("#", "Check (path :: test name)", "Kind", "Base run"),
                          f"{path} (checks table)")
    na_body = find_section(text, "Not automatable")
    na_rows = []
    if na_body is not None and not na_body.strip().lower().startswith("none"):
        try:
            _, na_rows = first_table(na_body, ("#",), f"{path} (Not automatable)")
        except ArtifactError:
            na_rows = []
    return rows, na_rows


CHECK_PATH_RE = re.compile(r"`([^`]+)`\s*::")


# A Covers cell that starts with Property, whatever Markdown decorates it
# (`Property: x` in backticks, **Property**: x).
PROPERTY_RE = re.compile(r"^[\W_]*property(?![a-z0-9])", re.IGNORECASE)
# A Property part after another part of the same cell (`Example, Property: x`).
PROPERTY_PART_RE = re.compile(r",[\W_]*property[\W_]*:", re.IGNORECASE)


def is_property(row):
    """A MANIFEST row for a property-based check: its Covers cell reads
    `Property: <the invariant>`. It is extra to the condition's Example and
    Edge checks, so it stands in for neither."""
    return bool(PROPERTY_RE.match(row.get("Covers", "")))


def shares_property(row):
    """A row whose Covers names another part and then a Property part: a
    property-based check has a row of its own."""
    covers = row.get("Covers", "")
    return not PROPERTY_RE.match(covers) and bool(PROPERTY_PART_RE.search(covers))


def property_library(artifact_dir):
    """The property-based testing library profile.md's Property testing line
    names, backticks included; "" when it names none or has no such line (a
    saved profile without the key, a run started before the line existed)."""
    profile = Path(artifact_dir) / "profile.md"
    if profile.is_file():
        for line in profile.read_text(encoding="utf-8").splitlines():
            if line.startswith("- **Property testing:**"):
                value = line.split(":**", 1)[1].strip()
                return "" if value.lower().startswith("none") else value
    return ""


def check_path(cell):
    match = CHECK_PATH_RE.search(cell)
    return match.group(1).strip() if match else None


# How the Base run of a check written after the build starts: the acceptance
# tester's fault mode adds it once the running application showed a fault no
# committed check caught, and proves it on the code as built, where it fails.
# It never ran on the untouched tree, and never reads as if it had.
BUILT_FAIL = "failed on the built code"
# The Not automatable row (`<id> (Running)`) for such a fault that no test the
# repo can run reaches: its proxy is the `autodev.py app do` call that showed it.
RUNNING_ROW = "(Running)"


def after_build(row):
    """Whether MANIFEST.md row `row` is a check written after the build, for a
    fault seen in the running application (its Base run starts BUILT_FAIL)."""
    return row.get("Base run", "").strip().strip("`*_ ").lower().startswith(BUILT_FAIL)


# A tester's scope that names its conditions: `ONLY conditions P1, PS2: <why>`.
ONLY_RE = re.compile(r"ONLY conditions ([^:]+):")


def only_ids(scope):
    """The condition ids a scope names (`ONLY conditions <ids>: …`), or []."""
    match = ONLY_RE.match(scope or "")
    return [condition_id(x) for x in match.group(1).split(",") if x.strip()] if match else []


def base_run_results(path):
    """{test name: result text} from a base-run/<id>.txt file's Result lines."""
    results, in_result = {}, False
    for line in read(path).splitlines():
        if line.startswith("Result:"):
            in_result, line = True, line[len("Result:"):]
        elif line.startswith(("Output:", "Commit:", "Command:")):
            in_result = False
            continue
        if not in_result or not line.strip():
            continue
        name, sep, result = line.strip().rpartition(": ")
        # `<name>: failed: <reason>` — split at the first `: failed`/`: passed`.
        match = re.match(r"(.*?):\s*(failed\b.*|passed\b.*|not re-run \(repair\).*)$",
                         line.strip())
        if match:
            results[match.group(1).strip().strip('"')] = match.group(2).strip()
        elif sep:
            results[name.strip().strip('"')] = result.strip()
    return results


# SPEC_EVAL.md's section for what a probe showed the change alters without
# a condition asking for it (templates/instructions/verifier/old-code.md, in
# step 7 of agents/verifier.md): one bullet each.
BEHAVIOR_CHANGES = "Behavior changes no condition asked for"


def behavior_changes(body):
    """(the changes, problems) from the BEHAVIOR_CHANGES section's body: each
    `- ` bullet as one line, with the lines that continue it (indented or
    not, up to a blank line; a paragraph in `<…>`, the template's note, is not
    read). A section that says `None…` or `Not checked…`,
    as plain text or as its one bullet, lists none, and so does one missing
    (a report written before the section existed). A section that says both
    (none, and a change) is a problem, and its changes are still listed:
    never dropped."""
    text = (body or "").strip()
    if not text:
        return [], []
    said_none = ("none", "not checked")
    bullets, lead = [], []
    for part in re.split(r"\n[ \t]*\n", text):
        part = part.strip()
        if part.startswith("<") and part.endswith(">"):
            continue  # the template's own note, left in
        current = None
        for line in part.splitlines():
            if line.startswith(("- ", "* ")):
                current = [line[2:].strip()]
                bullets.append(current)
            elif current is not None:
                current.append(line.strip())
            else:
                lead.append(line.strip())
    changes = [" ".join(b) for b in bullets]
    nothing = [c for c in changes if c.lower().startswith(said_none)]
    changes = [c for c in changes if not c.lower().startswith(said_none)]
    lead_none = bool(lead) and lead[0].lower().startswith(said_none)
    head = f"`## {BEHAVIOR_CHANGES}`"
    if changes and (nothing or lead_none):
        return changes, [(f"{head} says there is none and also lists a change: "
                          "keep the `- ` line for each change and drop the rest")]
    if changes and lead:
        return changes, [(f"{head} holds text outside its `- ` lines "
                          f"(`{lead[0][:60]}`): start each change with `- ` and "
                          "indent or join the lines that continue it")]
    if not changes and not nothing and not lead_none:
        return [], [(f"{head} holds no `- ` line: write one per change, or `None.` "
                     "(or `Not checked: <why>`)")]
    return changes, []


# SPEC_EVAL.md's section for a fault the running-system pass showed that no
# committed check catches (agents/verifier.md, step 9): one bullet each,
# `- <condition ID>: <what a user or caller gets, and what the condition says>`.
RUNNING_FAULTS = "Faults the running system showed"
FAULT_RE = re.compile(r"^[`*_\s]*(?:condition\s+)?(" + CONDITION_ID_PATTERN
                      + r")[`*_\s]*:\s*(\S.*)$", re.IGNORECASE)


def running_faults(body):
    """([(condition id, what was seen)], problems) from the RUNNING_FAULTS
    section's body: each `- <condition ID>: <text>` bullet, with the lines that
    continue it (an earlier run's `2:` or `C2:` reads as `P2:`). A section that
    says `None…`, as plain text or as its one bullet, lists none, and so does one
    missing (a report
    written before the section existed) or holding only the template's note (a
    paragraph in `<…>`). Any other line is a problem, whether a bullet that
    names no condition or text that is no bullet (`2: …`, `1. 2: …`): a fault
    is never dropped for its format."""
    faults, problems, current = [], [], None
    head = f"`## {RUNNING_FAULTS}`"
    for part in re.split(r"\n[ \t]*\n", (body or "").strip()):
        part = part.strip("\n")
        if part.strip().startswith("<") and part.strip().endswith(">"):
            continue  # the template's own note, left in
        current = None
        for line in part.splitlines():
            if not line.strip():
                continue
            if line.startswith(("- ", "* ")):
                current = None
                item = line[2:].strip()
                if item.lower().startswith("none"):
                    continue
                match = FAULT_RE.match(item)
                if match:
                    current = [condition_id(match.group(1)), match.group(2).strip()]
                    faults.append(current)
                else:
                    problems.append(f"{head}: `{item[:60]}` does not start with a "
                                    "condition's ID and a colon (`- P2: …`)")
            elif current is not None and line[:1] in " \t":
                current[1] += " " + line.strip()
            elif line.strip().lower().startswith("none"):
                current = None
            else:
                current = None
                problems.append(f"{head}: `{line.strip()[:60]}` is not a `- <condition "
                                "ID>: …` line, a line that continues one (indented), or "
                                "`None.`")
    return [(cid, text) for cid, text in faults], problems


def spec_eval(path):
    """SPEC_EVAL.md: {rows, integrity, survivors, defective, unresolved,
    behavior_changes, running_faults}. A row has no `Level` key (verified_level
    reads the cell) in a report written before the column existed."""
    text = read(path)
    head = text.split("\n## ")[0]
    _, rows = first_table(head, ("#", "Verdict", "Tier", "Evidence"),
                          f"{path} (verdict table)")
    integrity = []
    body = find_section(text, "Test integrity")
    if body is not None:
        for header, table in tables(body):
            if "Judgment" in header:
                integrity = table
    survivors = []
    body = find_section(text, "Mutation")
    if body is not None:
        for header, table in tables(body):
            if "Mutant" in header:
                survivors = table
    defective = (find_section(text, "Defective acceptance checks") or "").strip()
    unresolved = (find_section(text, "Unresolved") or "").strip()
    mutation_line = ""
    if body is not None:
        mutation_line = next((ln for ln in body.splitlines() if ln.strip()), "")
    return {"rows": rows, "integrity": integrity, "survivors": survivors,
            "defective": "" if defective.lower().startswith("none") else defective,
            "unresolved": unresolved, "mutation_line": mutation_line.strip(),
            "behavior_changes": behavior_changes(find_section(text, BEHAVIOR_CHANGES))[0],
            "running_faults": running_faults(find_section(text, RUNNING_FAULTS))[0]}


def header_line(text, prefix):
    for line in text.splitlines():
        if line.strip().startswith(prefix):
            return line.strip()
    return ""


# A quality-gate report's statuses (lint/<REPORT>.md's first line), and the
# start of the `Scope:` line of a test check run only on the change's tests.
LINT_STATUSES = ("pass", "fail", "skipped")
SCOPED_PREFIX = "the change's tests"


def lint_report(path):
    """A quality-gate report: {status: pass | fail | skipped | '' (missing or
    not one of them), scope: the `Scope:` line's text ('' when it has none, as
    a report from before scoped gates), command: the `Command:` line's command}."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    lines = text.splitlines()
    first = lines[0].rstrip() if lines else ""
    status = next((s for s in LINT_STATUSES if first.endswith(s)), "")
    scope = header_line(text, "- **Scope:**")[len("- **Scope:**"):].strip()
    command = header_line(text, "- **Command:**")[len("- **Command:**"):].strip()
    if len(command) > 1 and command.startswith("`") and command.endswith("`"):
        command = command[1:-1]
    return {"status": status, "scope": scope, "command": command}


# PLAN.md's `Review effort:` line: the effort the planner recommends for
# the Phase 6 reviewer (`record` requires it on a FITS plan; anything else
# read there, after a fix at a stop say, means high). A high-risk run's
# reviewer runs at xhigh whatever it says (cmd_next.review_effort).
REVIEW_EFFORTS = ("high", "xhigh")
DEFAULT_REVIEW_EFFORT = "high"
REVIEW_EFFORT_RE = re.compile(r"^[-*_\s]*review effort[*_\s]*:[*_\s]*([^\s—–]*)",
                              re.IGNORECASE)


def review_effort(text):
    """The first word of the plan's `Review effort:` line, lowercased, or None
    when it has no such line. The caller checks it is one of REVIEW_EFFORTS."""
    for line in text.splitlines():
        m = REVIEW_EFFORT_RE.match(line)
        if m:
            return m.group(1).strip("*_`.,;").lower()
    return None


# PLAN.md's and a plan review's `Risk:` line: the tier the planner proposes and
# the critic confirms or raises.
RISKS = ("standard", "high")
RISK_RE = re.compile(r"^[-*_\s]*risk[*_\s]*:[*_\s]*([^\s—–]*)", re.IGNORECASE)
VERDICT_RE = re.compile(r"^[-*_\s]*verdict[*_\s]*:[*_\s]*([^\s—–]*)", re.IGNORECASE)
BLOCKER_RE = re.compile(r"^###\s+(B\d+)\.?\s*(.*)$")


def first_word(text, pattern):
    """The first word after a `Key:` line `pattern` matches, lowercased, or None."""
    for line in text.splitlines():
        m = pattern.match(line)
        if m:
            return m.group(1).strip("*_`.,;").lower()
    return None


def risk(text):
    """The first word of a `Risk:` line, lowercased, or None when there is none.
    The caller checks it is one of RISKS."""
    return first_word(text, RISK_RE)


def plan_review(path):
    """A plan review: {verdict, risk, blockers: [{id, text, evidence, change}],
    problems}. `problems` lists what doesn't follow the template."""
    text = read(path)
    verdict = (first_word(text, VERDICT_RE) or "").upper()
    tier = risk(text)
    problems = []
    if verdict not in ("APPROVE", "REVISE"):
        problems.append(f"`Verdict:` must be APPROVE or REVISE (found: {verdict or 'nothing'})")
    if tier not in RISKS:
        problems.append(f"`Risk:` must be {' or '.join(RISKS)} (found: {tier or 'nothing'})")
    body = find_section(text, "Blockers")
    if body is None:
        problems.append("no `## Blockers` section")
        body = ""
    if find_section(text, "Notes") is None:
        problems.append("no `## Notes` section")
    blockers, current = [], None
    for line in body.splitlines():
        m = BLOCKER_RE.match(line.strip())
        if m:
            current = {"id": m.group(1), "text": m.group(2).strip(), "evidence": "",
                       "change": ""}
            blockers.append(current)
            continue
        sub = re.match(r"^\s*[-*]\s*(Evidence|Change)\s*:\s*(.*)$", line, re.IGNORECASE)
        if sub and current is not None:
            current[sub.group(1).lower()] = sub.group(2).strip()
    for b in blockers:
        problems += [f"blocker {b['id']} has no `{key.title()}:` line"
                     for key in ("evidence", "change") if not b[key]]
    if len(blockers) > 7:
        problems.append(f"{len(blockers)} blockers: at most 7 (more means the plan should "
                        "be redone; say so as one blocker)")
    if verdict == "APPROVE" and blockers:
        problems.append(f"verdict APPROVE but {len(blockers)} blocker(s) listed")
    if verdict == "REVISE" and not blockers:
        problems.append("verdict REVISE but no `### B<n>.` blocker listed")
    return {"verdict": verdict, "risk": tier, "blockers": blockers, "problems": problems}
