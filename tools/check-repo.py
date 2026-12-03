#!/usr/bin/env python3
"""Check that the files in this repo agree with each other.

Run from anywhere: python3 tools/check-repo.py
Exit 0 when every check passes, 1 when any fails (each failure is printed).

Checks:
- every JSON file parses;
- plugin.json and marketplace.json agree on the plugin's name and description;
- every helper script is executable and starts with a python3 shebang;
- every agent file has name, model, effort and tools in its frontmatter, and its
  model, effort and turn cap (`maxTurns`, `—` when it sets none) match the
  worker tables in SKILL.md and README.md;
- every file path SKILL.md and README.md name under references/, scripts/ or
  templates/ exists, and README.md names every helper script;
- every agent file's {{slots}} are slots `autodev.py brief` knows (AUTO, CALLER
  or OPTIONAL in scripts/lib/briefs.py), its Result block lists exactly the
  `next` tokens briefs.RESULTS allows, and every templates/<file> it names
  exists; every worker in briefs.RESULTS has an agent file and vice versa;
- no agent file tells a worker to run `cd … && git`, a `$(…)`
  substitution or a shell variable, which a headless permission check refuses,
  or (outside profiler, lookup and triager, whose reply is read) to end with a
  prose summary (`Return: …`, `Say what you changed`), which nothing reads: a
  worker's reply is its result block;
- no agent file mentions the held-back checks experiment (it is off by
  default, and its instructions reach a worker only through a brief slot that
  reads `none` otherwise), agents/coder.md and agents/fixer.md never use the
  tester's and verifier's `{{run_notes}}` slot, and every worker that has such
  a slot has its instructions in templates/held-back/;
- every part file under templates/instructions/<worker>/ (the parts of a
  worker's instructions only some spawns need, which its brief carries) has an
  entry in scripts/lib/instructions.py PARTS and every entry has its file; a
  part's {{slots}} are slots `brief` fills for that worker; its slot stands
  exactly once, on a line of its own, in the agent file or another part (never
  its own), to mark where it goes;
  and the agent files' rules above (no refused command form, no summary, no
  word of the held-back checks, no missing template) apply to it;
- agents/code-reviewer.md gives each panel slot in scripts/lib/cmd_next.py
  SLOTS one lens of its own (a `- **R<k> — <lens>.**` line), and no lens to a
  slot the panel lacks;
- every template a script parses exists in templates/;
- every file a command in hooks/hooks.json names under ${CLAUDE_PLUGIN_ROOT}
  exists, and each hook it runs exits 0 whatever happens (it says so in its
  docstring: a SubagentStop hook's exit 2 would keep a worker from stopping);
- every evals/files/ path a string in evals/evals.json names exists (the
  setup and expectations as well as each eval's `files`);
- SKILL.md's description fits Claude Code's 1024-character limit;
- references/plan.md and SKILL.md never tell the orchestrator to run Phase 1's
  setup by hand (profile-path.py, validate-config.py, `autodev.py init`,
  `init --continue`, `brief profiler`, `brief lookup`): `next --repo` does it;
- no file names a path from one person's machine: a home directory such as
  /Users/<name>, /home/<name> or C:\\Users\\<name>, or a folder of their own
  under ~ or $HOME (such a path must start with a dot directory, like
  ~/.claude or ~/.config, or be ~/…).
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "skills" / "auto-dev"
SKILL = SKILL_DIR / "SKILL.md"
README = ROOT / "README.md"

errors = []


def fail(msg):
    errors.append(msg)


def check_json():
    for path in sorted(ROOT.rglob("*.json")):
        if ".git" in path.parts:
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            fail(f"{path.relative_to(ROOT)}: does not parse: {exc}")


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


def check_scripts():
    for path in sorted((SKILL_DIR / "scripts").glob("*.py")):
        rel = path.relative_to(ROOT)
        if not os.access(path, os.X_OK):
            fail(f"{rel}: not executable (chmod +x)")
        with path.open(encoding="utf-8") as fh:
            if fh.readline().strip() != "#!/usr/bin/env python3":
                fail(f"{rel}: first line is not #!/usr/bin/env python3")


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if not m:
        return None
    fields = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            fields[key.strip()] = value.strip()
    return fields


# A worker-table row: | ... | `auto-dev:<x>` | `<model>` · <effort> | <turn cap> |
# (the turn cap: digits, or `—` for none; None when the row has no such cell).
ROW = re.compile(r"\|\s*`auto-dev:([a-z-]+)`\s*\|\s*`([a-z]+)`\s*·\s*([a-z]+)\s*\|"
                 r"(?:[ \t]*([^|\n]*?)[ \t]*\|)?")
NO_CAP = "—"


def table_rows(path):
    return {m.group(1): (m.group(2), m.group(3), m.group(4))
            for m in ROW.finditer(path.read_text(encoding="utf-8"))}


def check_agents(agents_dir=ROOT / "agents", tables=None):
    tables = {(t.relative_to(ROOT) if t.is_relative_to(ROOT) else t): table_rows(t)
              for t in (tables or (SKILL, README))}
    agents = {}
    for path in sorted(agents_dir.glob("*.md")):
        rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        fm = frontmatter(path)
        if fm is None:
            fail(f"{rel}: no frontmatter")
            continue
        missing = [k for k in ("name", "model", "effort", "tools") if not fm.get(k)]
        if missing:
            fail(f"{rel}: frontmatter is missing {', '.join(missing)}")
            continue
        if fm["name"] != f"auto-dev-{path.stem}":
            fail(f"{rel}: name is {fm['name']!r}, expected 'auto-dev-{path.stem}'")
        cap = fm.get("maxTurns")
        if cap is not None and not cap.isdigit():
            fail(f"{rel}: maxTurns is {cap!r}, not a whole number")
        agents[path.stem] = (fm["model"], fm["effort"], cap or NO_CAP)
    for table, rows in tables.items():
        for agent, setting in agents.items():
            if agent not in rows:
                fail(f"{table}: worker table has no row for auto-dev:{agent}")
                continue
            row = rows[agent]
            if row[:2] != setting[:2]:
                fail(f"{table}: auto-dev:{agent} is {row[0]} · {row[1]}, "
                     f"but agents/{agent}.md says {setting[0]} · {setting[1]}")
            if row[2] != setting[2]:
                fail(f"{table}: auto-dev:{agent}'s Turn cap is "
                     f"{row[2] if row[2] else 'missing'}, but agents/{agent}.md says "
                     f"{setting[2]}" + (" (no maxTurns)" if setting[2] == NO_CAP else
                                        " (maxTurns)"))
        for agent in rows.keys() - agents.keys():
            fail(f"{table}: worker table names auto-dev:{agent}, which has no agents/ file")


# A headless run refuses these forms even when the command is allowed, and a
# worker that copies one from its instructions can stop on the refusal.
REFUSED_FORMS = [(re.compile(r"\$\((?!…\))"), "a `$(…)` substitution"),
                 (re.compile(r"\bcd (?!<path>)[^`\n]*&&\s*git\b"), "a `cd … && git` prefix"),
                 (re.compile(r"\$(?:[A-Za-z_?@#*]|\{|\d)"), "a shell variable")]

# The orchestrator reads a worker's result block and files, never a summary
# above it; writing one costs the worker time and the orchestrator context.
REPLY_READ = {"profiler.md", "lookup.md", "triager.md"}  # their reply is the answer
SUMMARY_ASK = re.compile(r"\bReturn(?::\s| a (?:structured )?summary| the findings)"
                         r"|\b(?:Say|Report) what (?:you )?changed")


def command_problems(name, text, reply_read=False):
    """Fail each line of a worker's instructions (`name`, as reported) that
    gives a form a permission check refuses or asks for a summary."""
    for n, line in enumerate(text.splitlines(), 1):
        for pattern, what in REFUSED_FORMS:
            if pattern.search(line):
                fail(f"{name}:{n}: gives {what}; write the command plainly "
                     "(`git -C <path>`, a literal value from the brief)")
        if not reply_read and SUMMARY_ASK.search(line):
            fail(f"{name}:{n}: asks for a prose summary nothing reads; put it in "
                 "an artifact or the result block, or say what goes above the block")


def check_agent_commands(agents_dir=ROOT / "agents"):
    for path in sorted(agents_dir.glob("*.md")):
        command_problems(path.name, path.read_text(encoding="utf-8"),
                         path.name in REPLY_READ)


PATH_REF = re.compile(r"(?:skills/auto-dev/)?((?:references|scripts|templates)/[\w.-]+\.(?:md|py))")


def check_paths():
    for doc in (SKILL, README):
        text = doc.read_text(encoding="utf-8")
        for ref in sorted(set(PATH_REF.findall(text))):
            if "<" in ref or not (SKILL_DIR / ref).exists():
                fail(f"{doc.relative_to(ROOT)}: names {ref}, which does not exist")
    readme = README.read_text(encoding="utf-8")
    for path in sorted((SKILL_DIR / "scripts").glob("*.py")):
        if path.name not in readme:
            fail(f"README.md: does not mention scripts/{path.name} (see Dependencies)")


# Templates a script reads by name (scripts/lib/artifacts.py and cmd_*.py).
PARSED_TEMPLATES = ("PLAN.md", "PLAN_REVIEW.md", "MANIFEST.md", "SPEC_EVAL.md",
                    "R.md", "VOTES.md", "CODE_REVIEW.md", "SECURITY_REVIEW.md", "lint.md",
                    "corrections.md", "pr-body.md", "rubric.md")
TEMPLATE_REF = re.compile(r"templates/([\w.-]+\.md)")
NEXT_LINE = re.compile(r"^next: (.+)$", re.MULTILINE)


def load_briefs():
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
    from lib import briefs  # the scripts dir is only on sys.path from here
    return briefs


def check_briefs(agents_dir=ROOT / "agents"):
    briefs = load_briefs()
    agents = {p.stem: p.read_text(encoding="utf-8") for p in Path(agents_dir).glob("*.md")}
    for worker in sorted(set(briefs.RESULTS) - set(agents)):
        fail(f"scripts/lib/briefs.py: RESULTS names {worker}, which has no agents/ file")
    for worker, text in sorted(agents.items()):
        rel = f"agents/{worker}.md"
        if worker not in briefs.RESULTS:
            fail(f"{rel}: no entry in scripts/lib/briefs.py RESULTS")
            continue
        for slot in sorted(set(briefs.SLOT_RE.findall(text))):
            if briefs.kind(worker, slot) is None:
                fail(f"{rel}: slot {{{{{slot}}}}} is not AUTO, CALLER or OPTIONAL in "
                     "scripts/lib/briefs.py")
        block = re.search(r"```auto-dev-result\n(.*?)```", text, re.DOTALL)
        if not block:
            fail(f"{rel}: no ```auto-dev-result block in its Result section")
        else:
            line = NEXT_LINE.search(block.group(1))
            tokens = {t.strip() for t in line.group(1).split("|")} if line else set()
            if tokens != briefs.RESULTS[worker]:
                fail(f"{rel}: Result block's next tokens {sorted(tokens)} differ from "
                     f"briefs.RESULTS {sorted(briefs.RESULTS[worker])}")
        for name in sorted(set(TEMPLATE_REF.findall(text))):
            if not (SKILL_DIR / "templates" / name).exists():
                fail(f"{rel}: names templates/{name}, which does not exist")
    for name in PARSED_TEMPLATES:
        if not (SKILL_DIR / "templates" / name).exists():
            fail(f"templates/{name} is missing: a script parses it")



# The held-back checks experiment (scripts/lib/held_back.py): which slot may
# carry its instructions to which worker, and the words no agent file uses.
HELD_BACK_SLOTS = {"run_notes": ("acceptance-tester", "verifier"),
                   "extra_rules": ("coder", "fixer", "reviewer")}
HELD_BACK_WORDS = re.compile(r"held[- _]back|hold\w*\s+(?:some\s+)?checks?\s+back",
                             re.IGNORECASE)
HELD_BACK_NOTES = {"acceptance-tester": "tester", "verifier": "verifier",
                   "coder": "coder", "fixer": "coder", "reviewer": "reviewer"}


def check_held_back(agents_dir=ROOT / "agents", notes_dir=None):
    notes_dir = notes_dir or SKILL_DIR / "templates" / "held-back"
    briefs = load_briefs()
    for path in sorted(Path(agents_dir).glob("*.md")):
        text, worker = path.read_text(encoding="utf-8"), path.stem
        rel = f"agents/{path.name}"
        if HELD_BACK_WORDS.search(text):
            fail(f"{rel}: mentions held-back checks: with the experiment off no "
                 "worker hears of it; put the instructions in "
                 "templates/held-back/ and reach them through a slot")
        used = set(briefs.SLOT_RE.findall(text))
        for slot, workers in HELD_BACK_SLOTS.items():
            if slot in used and worker not in workers:
                fail(f"{rel}: uses {{{{{slot}}}}}, which carries the held-back checks' "
                     f"instructions for {' and '.join(workers)} only")
        if used & set(HELD_BACK_SLOTS):
            note = Path(notes_dir) / f"{HELD_BACK_NOTES.get(worker, worker)}.md"
            if not note.is_file():
                fail(f"{rel}: has a slot for the held-back checks' instructions, but "
                     f"templates/held-back/{note.name} does not exist")


# The parts of a worker's instructions that only some spawns need
# (scripts/lib/instructions.py): templates/instructions/<worker>/<part>.md.
PARTS_DIR = SKILL_DIR / "templates" / "instructions"


def load_instructions():
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
    from lib import instructions  # the scripts dir is only on sys.path from here
    return instructions


def check_parts(parts_dir=PARTS_DIR, agents_dir=ROOT / "agents", table=None):
    """Every part file is in instructions.PARTS and every part it names exists;
    a part's slots are slots `brief` knows for its worker; its slot stands
    exactly once, on a line of its own, in the worker's agent file or another
    of its parts (never its own), to mark where it goes; and the rules for agent
    files apply to it."""
    briefs, instructions = load_briefs(), load_instructions()
    table = instructions.PARTS if table is None else table
    parts_dir, agents_dir = Path(parts_dir), Path(agents_dir)
    named = {(p.worker, p.name) for p in table}
    for path in sorted(parts_dir.glob("*/*.md")):
        if (path.parent.name, path.stem) not in named:
            fail(f"templates/instructions/{path.parent.name}/{path.name}: no entry in "
                 "scripts/lib/instructions.py PARTS, so no brief carries it")
    texts = {}
    for part in table:
        rel = f"templates/instructions/{part.worker}/{part.name}.md"
        path = parts_dir / part.worker / f"{part.name}.md"
        if not path.is_file():
            fail(f"scripts/lib/instructions.py: PARTS names {rel}, which does not exist")
            continue
        raw = path.read_text(encoding="utf-8")
        if not raw.startswith("<!--") or "-->" not in raw.split("\n", 1)[0]:
            fail(f"{rel}: its first line is not a comment saying what it is "
                 "(`brief` carries everything below it)")
        texts[part] = raw.split("-->", 1)[-1]
    for part, text in texts.items():
        rel = f"templates/instructions/{part.worker}/{part.name}.md"
        for slot in sorted(set(briefs.SLOT_RE.findall(text))):
            if briefs.kind(part.worker, slot) is None:
                fail(f"{rel}: slot {{{{{slot}}}}} is not one `brief` fills for "
                     f"{part.worker} (AUTO, CALLER or OPTIONAL in scripts/lib/briefs.py, "
                     "or a part's slot in scripts/lib/instructions.py)")
        command_problems(rel, text, f"{part.worker}.md" in REPLY_READ)
        if HELD_BACK_WORDS.search(text):
            fail(f"{rel}: mentions held-back checks: with the experiment off no "
                 "worker hears of it; put the instructions in templates/held-back/")
        for name in sorted(set(TEMPLATE_REF.findall(text))):
            if not (SKILL_DIR / "templates" / name).exists():
                fail(f"{rel}: names templates/{name}, which does not exist")
    for worker, slot in sorted({(p.worker, p.slot) for p in texts}):
        # Where the part goes: one line holding only its slot, in the agent
        # file or in another of the worker's parts, and no other mention.
        agent = agents_dir / f"{worker}.md"
        homes = [agent.read_text(encoding="utf-8")] if agent.is_file() else []
        homes += [t for p, t in texts.items() if p.worker == worker and p.slot != slot]
        uses = sum(home.count(f"{{{{{slot}}}}}") for home in homes)
        lines = sum(instructions.LINE_RE.findall(home).count(slot) for home in homes)
        own = sum(t.count(f"{{{{{slot}}}}}") for p, t in texts.items()
                  if p.worker == worker and p.slot == slot)
        names = ", ".join(sorted(f"{p.name}.md" for p in texts
                                 if p.worker == worker and p.slot == slot))
        if uses != 1 or lines != 1:
            fail(f"templates/instructions/{worker}/ ({names}): {{{{{slot}}}}} must "
                 f"stand exactly once in agents/{worker}.md and its other parts, on a "
                 f"line of its own, to mark where it goes; it stands {uses} time(s), "
                 f"{lines} on a line of its own")
        if own:
            fail(f"templates/instructions/{worker}/ ({names}): names its own slot "
                 f"{{{{{slot}}}}}, so `brief` would place it inside itself")


# A panel reviewer's lens in agents/code-reviewer.md: `- **R1 — <lens>.** …`.
LENS_LINE = re.compile(r"^[ \t]*- \*\*(R\d+) — (.+?)\.?\*\*", re.MULTILINE)


def panel_lenses(text):
    """The (slot, lens) pairs an agent file's lens lines give, in file order."""
    return [(slot, lens.strip()) for slot, lens in LENS_LINE.findall(text)]


def load_panel_slots():
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
    from lib import cmd_next  # the scripts dir is only on sys.path from here
    return cmd_next.SLOTS


def check_panel_lenses(agents_dir=ROOT / "agents", slots=None):
    rel = "agents/code-reviewer.md"
    slots = tuple(load_panel_slots() if slots is None else slots)
    try:
        text = (Path(agents_dir) / "code-reviewer.md").read_text(encoding="utf-8")
    except OSError as exc:
        fail(f"{rel}: unreadable, so the panel's lenses can't be checked: {exc}")
        return
    lenses = {}
    for slot, lens in panel_lenses(text):
        lenses.setdefault(slot, []).append(lens)
    for slot in slots:
        given = lenses.get(slot, [])
        if not given:
            fail(f"{rel}: panel slot {slot} has no lens (a `- **{slot} — <lens>.**` line)")
        elif len(given) > 1:
            fail(f"{rel}: panel slot {slot} has {len(given)} lenses: {'; '.join(given)}")
    for slot in sorted(set(lenses) - set(slots)):
        fail(f"{rel}: gives a lens to {slot}, which is not a panel slot "
             f"(scripts/lib/cmd_next.py SLOTS: {', '.join(slots)})")
    owners = {}
    for slot in slots:
        for lens in lenses.get(slot, []):
            owners.setdefault(lens.lower(), []).append(slot)
    for lens, shared in sorted(owners.items()):
        if len(set(shared)) > 1:
            fail(f"{rel}: panel slots {', '.join(sorted(set(shared)))} share the lens "
                 f"{lens!r}; give each its own")

# A row of references/tables.md's _Codes_ table: `| P1 | <what> | <where> |`.
CODE_ROW = re.compile(r"^\|\s*([A-Z]+)1\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*$",
                      re.MULTILINE)


def load_codes():
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
    from lib import codes  # the scripts dir is only on sys.path from here
    return codes.CODES


def check_codes(tables=SKILL_DIR / "references" / "tables.md", codes=None):
    """Each code prefix is unique, and references/tables.md's _Codes_ table
    lists exactly lib/codes.py's CODES, in its order, with its words."""
    rel = "skills/auto-dev/references/tables.md"
    codes = tuple(load_codes() if codes is None else codes)
    prefixes = [prefix for prefix, _, _ in codes]
    for prefix in sorted({p for p in prefixes if prefixes.count(p) > 1}):
        fail(f"scripts/lib/codes.py: the code prefix {prefix} is given twice")
    try:
        text = Path(tables).read_text(encoding="utf-8")
    except OSError as exc:
        fail(f"{rel}: unreadable, so the codes can't be checked: {exc}")
        return
    section = re.search(r"^## Codes\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not section:
        fail(f"{rel}: no `## Codes` section")
        return
    listed = CODE_ROW.findall(section.group(1))
    if listed != [tuple(c) for c in codes]:
        fail(f"{rel}: the _Codes_ table does not match scripts/lib/codes.py CODES "
             f"(table: {', '.join(p for p, _, _ in listed) or 'no rows'}; "
             f"codes.py: {', '.join(prefixes)}); make the rows' prefixes, words and "
             "order the same")


# An eval fixture path, wherever it appears in evals.json. It ends on a name
# character, so a sentence's closing period isn't part of it. A path with a
# placeholder or glob (`<slug>`, `*`) is checked only up to that character.
EVAL_PATH = re.compile(r"(?<![\w./-])(?:skills/auto-dev/)?(evals/files/[\w./-]*[\w-])")


# The exit-codes line of a hook's docstring: `0  always`.
ALWAYS_0 = re.compile(r"^\s*0\s+always\b", re.MULTILINE)
HOOK_PATH = re.compile(r"\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+)")


def check_hooks(path=ROOT / "hooks" / "hooks.json"):
    """Each script hooks/hooks.json runs exists and says it always exits 0."""
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return  # check_json says so
    commands = [h.get("command", "") for groups in (data.get("hooks") or {}).values()
                for group in groups for h in group.get("hooks") or []]
    if not commands:
        fail(f"{path.relative_to(path.parent.parent)}: runs no command")
    for command in commands:
        for rel in HOOK_PATH.findall(command):
            script = path.parent.parent / rel
            if not script.is_file():
                fail(f"hooks/hooks.json: runs {rel}, which does not exist")
            elif not ALWAYS_0.search(script.read_text(encoding="utf-8")):
                fail(f"{rel}: a hook's exit codes must be `0  always`: a failing "
                     "hook must never keep a worker from stopping")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def check_eval_paths(evals=SKILL_DIR / "evals" / "evals.json"):
    try:
        data = json.loads(evals.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return  # check_json reports it
    rel = evals.relative_to(ROOT) if evals.is_relative_to(ROOT) else evals
    for ref in sorted({r for text in strings(data) for r in EVAL_PATH.findall(text)}):
        if not (SKILL_DIR / ref).exists():
            fail(f"{rel}: names {ref}, which does not exist")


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


def check_skill_description(path=SKILL):
    description = skill_description(path)
    if not description:
        fail(f"{path.name} has no description this check can read: write it as "
             "a `>-` block or a one-line value")
    elif len(description) > DESCRIPTION_LIMIT:
        fail(f"{path.name}'s description is {len(description)} characters; "
             f"the limit is {DESCRIPTION_LIMIT}")


# Phase 1's steps `next --repo` runs: the runbook must not hand them back.
RUNBOOK_SETUP = re.compile(r"profile-path\.py|validate-config\.py|autodev\.py init\b"
                           r"|init --continue|brief profiler|brief lookup")


def check_runbook_setup(paths=(SKILL_DIR / "references" / "plan.md", SKILL)):
    for path in paths:
        for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
            match = RUNBOOK_SETUP.search(line)
            if match:
                fail(f"{Path(path).name}:{n}: names `{match.group()}`, a setup step "
                     "`next --repo` runs; tell the orchestrator to run `next --repo` instead")


# A path only one person's machine has. ~/.claude, ~/.config and ~/… are fine:
# a tool fixes those, not the user's own folder layout.
PERSONAL_PATH = re.compile(r"(?<![\w.-])(?:/(?:Users|home)/|[A-Za-z]:[\\/]Users[\\/]"
                           r"|(?:~|\$HOME|\$\{HOME\})/(?=[\w-]))[\w.-]+")


def check_personal_paths(root=ROOT):
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached",
                             "--others", "--exclude-standard"],
                            capture_output=True, text=True, check=False)
    if listed.returncode != 0:
        fail(f"could not list the repo's files: {listed.stderr.strip()}")
        return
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
    check_scripts()
    check_agents()
    check_agent_commands()
    check_paths()
    check_briefs()
    check_held_back()
    check_parts()
    check_panel_lenses()
    check_codes()
    check_eval_paths()
    check_hooks()
    check_skill_description()
    check_runbook_setup()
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
