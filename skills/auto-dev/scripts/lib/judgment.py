"""The review's bookkeeping, as code: CODE_REVIEW.md built from the
reviewer's calls on its own findings (`JUDGMENT.md`).

The reviewer runs /code-review, which finds, verifies and ranks with its own
agents, keeps only the findings that verification kept, and judges each one
itself: which findings are one, whether each trigger path holds, its
category, whether it is on code this change didn't touch (pre-existing), the
detail lines a must-fix finding needs and the earlier must-fix findings'
status, and whether it covered its whole scope. It writes
review/pass-<n>/JUDGMENT.md, and `autodev.py review-build` applies the
rubric's fixed table and writes CODE_REVIEW.md (templates/CODE_REVIEW.md) and
the pass's corrections.md.
"""

import re
from pathlib import Path

from . import artifacts as art

MUST_FIX_CATEGORIES = ("correctness", "tests", "evidence", "acceptance-check")
ADVISORY_CATEGORIES = ("scope", "performance", "design", "conventions", "style")
CATEGORIES = MUST_FIX_CATEGORIES + ADVISORY_CATEGORIES
DETAIL_KEYS = ("Trigger path", "Judge", "Where", "Test", "Required change",
               "In plain words")
LEVEL = "Medium"  # one reviewer: never High
LOW = "Low"  # the reviewer could not cover its whole scope
COVERAGE_RE = re.compile(r"^Coverage:[ \t]*(.*)$", re.MULTILINE)
PARTIAL_RE = re.compile(r"coverage:\s*partial\s*[—-]*\s*(.*)$")


class JudgmentError(Exception):
    """JUDGMENT.md can't be used; the message lists why."""


def section(text, name):
    return art.find_section(text, name)


def snapshot_before(ad, pass_n):
    """review/pass-<n>/CODE_REVIEW.before.md: CODE_REVIEW.md as it stood before
    pass n, which every build of pass n starts from. Taken once; None when it
    can't be (the report already holds pass n or later, and no snapshot was
    taken before it did)."""
    path = Path(ad) / "review" / f"pass-{pass_n}" / "CODE_REVIEW.before.md"
    if path.exists():
        return path.read_text(encoding="utf-8")
    report = Path(ad) / "CODE_REVIEW.md"
    text = report.read_text(encoding="utf-8") if report.exists() else ""
    stamp = re.search(r"Latest pass:\s*(\d+)", text)
    if stamp and int(stamp.group(1)) >= pass_n:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text


# ---------------------------------------------------------------- the judgment

def parse_coverage(text, problems):
    """JUDGMENT.md's `Coverage:` line, above its first `##`: None for `full`,
    else the reason after `partial —`."""
    found = COVERAGE_RE.search(text.split("\n## ", 1)[0])
    value = found.group(1).strip() if found else ""
    kind = value.split(" ", 1)[0].rstrip(":—-").lower()
    if kind == "full":
        return None
    why = re.sub(r"^\S+\s*[—-]*\s*", "", value).strip()
    if kind != "partial" or len(why.split()) < 2:
        problems.append("the `Coverage:` line is `full`, or `partial — <why>` (what you "
                        f"could not cover, or the skill that did not finish), not `{value[:40]}`")
        return None
    return why


def parse_judgment(text, earlier_open):
    """JUDGMENT.md: ([judged finding], {earlier id: fixed|open}, the reason its
    coverage was partial or None), or JudgmentError listing every problem."""
    problems, judged = [], []
    partial = parse_coverage(text, problems)
    blocks = re.split(r"^## ", text, flags=re.MULTILINE)[1:]
    earlier = {}
    for block in blocks:
        head, _, body = block.partition("\n")
        head = head.strip()
        if head == "Earlier must-fix":
            for fid, status in re.findall(r"^- (C\d+):\s*(\S+)", body, re.MULTILINE):
                if status not in ("fixed", "open"):
                    problems.append(f"Earlier must-fix: {fid} is `{status}`, not fixed or open")
                earlier[fid] = status
            continue
        if not re.fullmatch(r"J\d+", head):
            problems.append(f"`## {head}`: a judged finding's heading is `## J<k>`")
            continue
        fields = {}
        for line in body.splitlines():
            match = re.match(r"^- ([A-Za-z ]+?):\s*(.*)$", line)
            if match:
                fields[match.group(1)] = match.group(2).strip()
            elif line.strip() and fields:
                problems.append(f"{head}: keep each line on one line (`{line.strip()[:60]}`)")
        item = {"label": head, **fields}
        category = fields.get("Category", "")
        if category not in CATEGORIES:
            problems.append(f"{head}: Category `{category}` is not one of "
                            f"{', '.join(CATEGORIES)}")
        holds = fields.get("Holds", "")
        kind = holds.split(" ", 1)[0].rstrip(":—-").lower()
        if kind not in ("yes", "no", "pre-existing"):
            problems.append(f"{head}: Holds is `yes`, `no — <why>` or `pre-existing — "
                            f"<why>`, not `{holds[:40]}`")
        elif kind != "yes" and len(holds.split()) < 3:
            problems.append(f"{head}: `Holds: {kind}` needs the reason after it")
        item["holds"] = kind
        item["why"] = re.sub(r"^\S+\s*[—-]*\s*", "", holds).strip()
        for key in ("Finding", "Location"):
            if not fields.get(key):
                problems.append(f"{head}: no `{key}:` line")
        if kind == "yes" and category in MUST_FIX_CATEGORIES:
            for key in DETAIL_KEYS:
                if not fields.get(key):
                    problems.append(f"{head}: a must-fix candidate needs `{key}:`")
        judged.append(item)
    for fid in earlier_open:
        if fid not in earlier:
            problems.append(f"Earlier must-fix: say whether {fid} is fixed or open")
    for fid in earlier:
        if fid not in earlier_open:
            problems.append(f"Earlier must-fix: {fid} is not an open must-fix finding of an "
                            "earlier pass")
    if problems:
        raise JudgmentError("\n".join(problems))
    return judged, earlier, partial


# ---------------------------------------------------------------- the earlier report

def table_rows(text, name, key="ID"):
    body = section(text, name) or ""
    for header, rows in art.tables(body):
        if key in header:
            return header, [r for r in rows if r.get(key, "").strip()]
    return None, []


def detail_blocks(text):
    """{id: the `### <id> — …` block, verbatim}."""
    return {m.group(1): m.group(0).rstrip()
            for m in re.finditer(r"^### (C\d+)\b.*?(?=^### |^## |\Z)", text,
                                 re.MULTILINE | re.DOTALL)}


def earlier_report(text):
    """What a later pass carries forward from the previous CODE_REVIEW.md."""
    if not text:
        return None
    partial = PARTIAL_RE.search(art.header_line(text, "**Overall confidence") or "")
    return {"must_fix": table_rows(text, "Must-fix")[1],
            "must_fix_blocks": detail_blocks(text),
            "advisory": table_rows(text, "Advisory")[1],
            "noise": table_rows(text, "Noise")[1],
            "pre_existing": table_rows(text, "Pre-existing", key="Finding")[1],
            "passes": table_rows(text, "Passes", key="Pass")[1],
            "partial": partial.group(1).strip() if partial else None}


def finding_key(title, location):
    """A pre-existing finding as rows identify it: its title and its file."""
    return (" ".join(title.split()).lower(),
            location.strip().strip("`").split(":", 1)[0].strip())


def ids_in(earlier):
    if not earlier:
        return []
    return [r["ID"].strip() for key in ("must_fix", "advisory", "noise")
            for r in earlier[key]]


# ---------------------------------------------------------------- the build

def row(*cells):
    return "| " + " | ".join(str(c).replace("|", "\\|") for c in cells) + " |"


def build(*, branch, pass_n, scope, tree, judgment_md, earlier_md):
    """(CODE_REVIEW.md text, {next, must_fix_open, open_ids: [ids],
    categories, judged: [{id, outcome}]}), or JudgmentError. A judged
    finding's outcome is must_fix, advisory, noise or pre-existing (no id):
    each that holds in a must-fix category is must-fix; one on code the change
    didn't touch is listed under `## Pre-existing` and never must-fix."""
    earlier = earlier_report(earlier_md)
    earlier_open = [r["ID"].strip() for r in (earlier or {}).get("must_fix", [])
                    if r.get("Status", "").strip().startswith("open")]
    judged, statuses, partial = parse_judgment(judgment_md, earlier_open)
    used = [int(m.group(1)) for m in (re.match(r"C(\d+)", i) for i in ids_in(earlier)) if m]
    next_id = max(used, default=0) + 1
    must, advisory, noise, pre = [], [], [], []
    # A finding on code the change didn't touch is listed once: a later pass
    # (an outside one runs /code-review again) may find it again.
    seen = {finding_key(r.get("Finding", ""), r.get("Location", ""))
            for r in (earlier or {}).get("pre_existing", [])}
    for item in judged:
        if item["holds"] == "pre-existing":
            item["outcome"] = "pre-existing"
            key = finding_key(item["Finding"], item["Location"])
            if key not in seen:
                seen.add(key)
                pre.append(item)
            continue
        item["id"] = f"C{next_id}"
        next_id += 1
        category = item["Category"]
        if item["holds"] == "no":
            noise.append(item)
            item["outcome"] = "noise"
        elif category in ADVISORY_CATEGORIES:
            advisory.append(item)
            item["outcome"] = "advisory"
        else:
            must.append(item)
            item["outcome"] = "must_fix"
    # A gap a pass could not cover stays: a later pass reviews only its own scope.
    gaps = [g for g in ((earlier or {}).get("partial"),
                        f"{partial} (pass {pass_n})" if partial else None) if g]
    coverage = ("partial — " + "; ".join(gaps)) if gaps else "full"
    head = (f"**Overall confidence: {LOW if gaps else LEVEL}** — reviewers finished: 1/1; "
            f"coverage: {coverage}")
    lines = [f"# Code review — {branch}", "", head,
             f"Latest pass: {pass_n} — scope: {scope}",
             f"Tree: {tree}",
             "\0counts\0", "", "## Must-fix",
             "| ID | Finding | Location | Category | Confidence | Status |",
             "|----|---------|----------|----------|------------|--------|"]
    blocks = []
    for r in (earlier or {}).get("must_fix", []):
        rid = r["ID"].strip()
        status = r.get("Status", "").strip()
        if status.startswith("open") and statuses.get(rid) == "fixed":
            status = f"fixed (pass {pass_n})"
        lines.append(row(rid, r.get("Finding", ""), r.get("Location", ""),
                         r.get("Category", ""), r.get("Confidence", ""), status))
        if rid in earlier["must_fix_blocks"]:
            blocks.append(earlier["must_fix_blocks"][rid])
    for item in must:
        lines.append(row(item["id"], item["Finding"], fmt_loc(item["Location"]),
                         item["Category"], LEVEL, "open"))
        blocks.append(detail(item))
    lines.append("")
    for block in blocks:
        lines += [block, ""]
    lines += ["## Advisory",
              "| ID | Finding | Location | Category | Confidence | Why advisory |",
              "|----|---------|----------|----------|------------|--------------|"]
    for r in (earlier or {}).get("advisory", []):
        lines.append(row(r["ID"].strip(), r.get("Finding", ""), r.get("Location", ""),
                         r.get("Category", ""), r.get("Confidence", ""),
                         r.get("Why advisory", "")))
    for item in advisory:
        lines.append(row(item["id"], item["Finding"], fmt_loc(item["Location"]),
                         item["Category"], "Low",
                         f"{item['Category']} is an advisory category"))
    lines += ["", "## Noise", "| ID | Finding | Why dismissed |",
              "|----|---------|---------------|"]
    for r in (earlier or {}).get("noise", []):
        lines.append(row(r["ID"].strip(), r.get("Finding", ""), r.get("Why dismissed", "")))
    for item in noise:
        lines.append(row(item["id"], item["Finding"], item["why"]))
    lines += ["", "## Pre-existing", "| Finding | Location | Category | Why pre-existing |",
              "|---------|----------|----------|------------------|"]
    for r in (earlier or {}).get("pre_existing", []):
        lines.append(row(r.get("Finding", ""), r.get("Location", ""), r.get("Category", ""),
                         r.get("Why pre-existing", "")))
    for item in pre:
        lines.append(row(item["Finding"], fmt_loc(item["Location"]), item["Category"],
                         item["why"]))
    lines += ["", "## Passes",
              "| Pass | Scope | Must-fix found | Pre-existing found |",
              "|------|-------|----------------|--------------------|"]
    for r in (earlier or {}).get("passes", []):
        if r.get("Pass", "").strip() != str(pass_n):
            lines.append(row(r.get("Pass", ""), r.get("Scope", ""),
                             r.get("Must-fix found", ""), r.get("Pre-existing found", "")))
    lines.append(row(pass_n, scope, len(must), len(pre)))
    text = "\n".join(lines) + "\n"
    open_ids = [r["ID"].strip() for r in (earlier or {}).get("must_fix", [])
                if r.get("Status", "").strip().startswith("open")
                and statuses.get(r["ID"].strip()) != "fixed"] + [i["id"] for i in must]
    fixed = sum(1 for r in (earlier or {}).get("must_fix", [])
                if not r.get("Status", "").strip().startswith("open")
                or statuses.get(r["ID"].strip()) == "fixed")
    advisory_n = len((earlier or {}).get("advisory", [])) + len(advisory)
    noise_n = len((earlier or {}).get("noise", [])) + len(noise)
    pre_n = len((earlier or {}).get("pre_existing", [])) + len(pre)
    counts = (f"Must-fix: {len(open_ids)} open · {fixed} fixed   ·   Advisory: {advisory_n}"
              f"   ·   Noise: {noise_n}   ·   Pre-existing: {pre_n}")
    text = text.replace("\0counts\0", counts, 1)
    return text, {"next": "MUST_FIX" if open_ids else "CLEAN",
                  "must_fix_open": len(open_ids), "open_ids": open_ids,
                  "judged": [{"id": i.get("id"), "outcome": i["outcome"]} for i in judged],
                  "categories": {**{r["ID"].strip(): r.get("Category", "").strip()
                                    for r in (earlier or {}).get("must_fix", [])},
                                 **{i["id"]: i["Category"] for i in must}}}


def fmt_loc(location):
    location = location.strip()
    return location if location.startswith("`") else f"`{location.strip('`')}`"


def detail(item):
    return "\n".join([f"### {item['id']} — {item['Finding']}"] +
                     [f"{key}: {item[key]}" for key in DETAIL_KEYS])
