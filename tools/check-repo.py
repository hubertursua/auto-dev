#!/usr/bin/env python3
"""Check that the files in this repo agree with each other.

Run from anywhere: python3 tools/check-repo.py
Exit 0 when every check passes, 1 when any fails (each failure is printed), 2
when it could not run (the repo's files can't be listed).

Checks:
- every JSON file parses;
- plugin.json and marketplace.json agree on the plugin's name and description,
  and plugin.json's version is X.Y.Z;
- every skill (skills/<name>/SKILL.md) has a `name` and a description that fits
  Claude Code's 1024-character limit;
- every repo file or folder README.md and CLAUDE.md name in backticks under
  skills/, bench/, tools/, tests/ or docs/ (a name with an extension or a
  trailing slash) exists;
- no file names a path from one person's machine: a home directory such as
  /Users/<name>, /home/<name> or C:\\Users\\<name>, or a folder of their own
  under ~ or $HOME (such a path must start with a dot directory, like
  ~/.claude or ~/.config, or be ~/…).
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
DOCS = (ROOT / "README.md", ROOT / "CLAUDE.md")

errors = []


def fail(msg):
    errors.append(msg)


def rel(path):
    """`path` relative to the repo when it is inside it, else as given."""
    try:
        return Path(path).resolve().relative_to(ROOT)
    except ValueError:
        return path


def check_json():
    for path in sorted(ROOT.rglob("*.json")):
        if ".git" in path.parts:
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            fail(f"{rel(path)}: does not parse: {exc}")


def check_plugin_metadata():
    try:
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text("utf-8"))
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text("utf-8"))
    except (OSError, ValueError) as exc:
        fail(f"plugin metadata unreadable: {exc}")
        return
    entries = [p for p in market.get("plugins", []) if p.get("name") == plugin.get("name")]
    if not entries:
        fail(f"marketplace.json has no plugin named {plugin.get('name')!r}")
    elif entries[0].get("description") != plugin.get("description"):
        fail("plugin.json and marketplace.json have different plugin descriptions")
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(plugin.get("version", ""))):
        fail(f"plugin.json version {plugin.get('version')!r} is not X.Y.Z")


# A file or folder in backticks under one of the repo's top folders: `bench/drive.py`,
# `bench/results/`. A name with neither an extension nor a trailing slash, such as the
# branch `docs/readme-refresh`, isn't taken for a path.
PATH_REF = re.compile(r"`((?:skills|bench|tools|tests|docs)/[\w./-]*(?:\.\w+|/))`")


def check_paths(docs=DOCS, root=ROOT):
    for doc in docs:
        if not doc.is_file():
            continue
        for ref in sorted(set(PATH_REF.findall(doc.read_text(encoding="utf-8")))):
            if not (root / ref.rstrip("/")).exists():
                fail(f"{doc.name}: names {ref}, which does not exist")


DESCRIPTION_LIMIT = 1024


def skill_description(path):
    """The frontmatter description as YAML reads it, or None when it is missing
    or written in a style this check doesn't parse (so the check fails rather
    than measure the wrong string). Handles a `>-` or `>` folded block and a
    one-line plain or quoted value."""
    m = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.DOTALL)
    lines = m.group(1).splitlines() if m else []
    for i, line in enumerate(lines):
        key, _, value = line.partition(":")
        if key != "description":
            continue
        value = value.strip()
        rest = lines[i + 1:]
        body = []
        for more in rest:
            if more.strip() and not more.startswith(" "):
                break
            body.append(more)
        while body and not body[-1].strip():
            body.pop()
        if value in (">", ">-"):
            # Fold: lines in a paragraph join with a space; each blank line
            # between paragraphs is one newline.
            out, blanks = "", 0
            for more in body:
                if not more.strip():
                    blanks += 1
                    continue
                if out:
                    out += "\n" * blanks if blanks else " "
                out += more.strip()
                blanks = 0
            return out + ("\n" if value == ">" else "")
        if not value or body or value[0] in ">|&*!%@`#":
            return None
        if value[0] in "'\"":
            if len(value) < 2 or value[-1] != value[0]:
                return None
            inner = value[1:-1]
            return inner.replace("''", "'") if value[0] == "'" else inner
        return value.split(" #")[0].rstrip()
    return None


def check_skill_description(path):
    description = skill_description(path)
    if not description:
        fail(f"{rel(path)} has no description this check can read: write it as "
             "a `>-` block or a one-line value")
    elif len(description) > DESCRIPTION_LIMIT:
        fail(f"{rel(path)}'s description is {len(description)} characters; "
             f"the limit is {DESCRIPTION_LIMIT}")


def check_skills(skills=SKILLS):
    found = sorted(skills.glob("*/SKILL.md"))
    if not found:
        fail("no skills/<name>/SKILL.md")
    for path in found:
        text = path.read_text(encoding="utf-8")
        if not re.search(r"^name: \S", text.split("\n---", 1)[0], re.MULTILINE):
            fail(f"{rel(path)} has no name in its frontmatter")
        check_skill_description(path)


# A path only one person's machine has. ~/.claude, ~/.config and ~/… are fine:
# a tool fixes those, not the user's own folder layout.
PERSONAL_PATH = re.compile(r"(?<![\w.-])(?:/(?:Users|home)/|[A-Za-z]:[\\/]Users[\\/]"
                           r"|(?:~|\$HOME|\$\{HOME\})/(?=[\w-]))[\w.-]+")


def check_personal_paths(root=ROOT):
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached",
                             "--others", "--exclude-standard"],
                            capture_output=True, text=True, check=False)
    if listed.returncode != 0:
        print(f"check-repo.py: could not list the repo's files: {listed.stderr.strip()}",
              file=sys.stderr)
        sys.exit(2)
    for name in sorted(set(filter(None, listed.stdout.split("\0")))):
        try:
            text = (root / name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            match = PERSONAL_PATH.search(line)
            if match:
                fail(f"{name}:{n}: names {match.group()}, a path from one person's "
                     "machine; write a placeholder such as /path/to/auto-dev")


def main():
    check_json()
    check_plugin_metadata()
    check_skills()
    check_paths()
    check_personal_paths()
    for msg in errors:
        print(f"FAIL {msg}")
    if errors:
        print(f"{len(errors)} problem(s).")
        return 1
    print("OK: repo files agree.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
