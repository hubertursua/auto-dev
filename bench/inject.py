#!/usr/bin/env python3
"""Seeded-defect injection for benchmark tasks. Never pushes or commits.

inject.py --task <task> --tree DIR [--check]

A task opts in with tasks/<task>/inject.json:

  {"describe": "<what the injection plants, for the report>",
   "after": {"worker": "coder", "next": ["BUILT"]},
   "steps": [<step>, ...]}

drive.py applies it once, to the run's worktree, the first time a spawn of
`after.worker` ends with one of `after.next` (any `next` when the list is
empty or missing), before the orchestrator's next step. The run's metrics.json
records what was applied, and when, under `injection`. By hand (to verify a
task), this script applies it to any working tree.

Steps, applied in order; if any fails, every file already touched is put back
and nothing is applied:

  {"kind": "patch", "file": "<patch in the task dir>"}
      `git apply` in the tree. For code the coder has no reason to touch.
  {"kind": "regex", "files": ["src/**/*.ts", ...], "exclude": ["<glob>", ...],
   "alternatives": [{"find": "<python regex>", "replace": "<replacement>"}, ...]}
      For code the coder wrote, whose exact text is unknown. Alternatives are
      tried in order; the first one that matches anywhere is applied to every
      line it matches in the listed files, and the rest are ignored. Lines that
      are comments (starting with //, /*, * or #) are skipped. Fails when no
      alternative matches.
  {"kind": "write", "path": "<repo-relative path>", "from": "<file in the task dir>"}
      Writes the file, replacing whatever is there. The result records whether
      it existed before (for a test file the prompt told the coder to create:
      whether the coder created it).

Exit 0 applied (or, with --check, would apply), 1 it does not apply to this
tree, 2 usage error. Prints the result as JSON.
"""
import argparse
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent
COMMENT = re.compile(r"^\s*(//|/\*|\*|#)")


class Skip(Exception):
    pass


def load(task):
    """The task's injection spec, or None when it has none."""
    path = BENCH / "tasks" / task / "inject.json"
    if not path.exists():
        return None
    spec = json.loads(path.read_text())
    spec.setdefault("after", {})
    spec["after"].setdefault("worker", "coder")
    spec["after"].setdefault("next", [])
    return spec


def wants(spec, worker, next_token):
    after = spec["after"]
    return worker == after["worker"] and (not after["next"] or next_token in after["next"])


def tracked_and_untracked(tree):
    p = subprocess.run(["git", "-C", str(tree), "ls-files", "-z", "-c", "-o", "--exclude-standard"],
                       capture_output=True, text=True, check=False)
    if p.returncode:
        raise Skip(f"git ls-files failed: {p.stderr.strip()}")
    return sorted(set(f for f in p.stdout.split("\0") if f))


def matches(rel, globs):
    # fnmatch's * also matches "/", so "src/*.ts" covers every depth; "src/**/*.ts"
    # is accepted as the same thing.
    return any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(rel, g.replace("**/", "")) for g in globs)


def step_patch(step, task_dir, tree, backup):
    patch = task_dir / step["file"]
    p = subprocess.run(["git", "-C", str(tree), "apply", "--numstat", str(patch)],
                       capture_output=True, text=True, check=False)
    files = [line.split("\t")[-1] for line in p.stdout.splitlines() if line.strip()]
    for rel in files:
        f = tree / rel
        backup.setdefault(rel, f.read_bytes() if f.exists() else None)
    p = subprocess.run(["git", "-C", str(tree), "apply", "--whitespace=nowarn", str(patch)],
                       capture_output=True, text=True, check=False)
    if p.returncode:
        raise Skip(f"git apply {step['file']} failed: {p.stderr.strip()}")
    return {"kind": "patch", "file": step["file"], "files": files}


def step_regex(step, task_dir, tree, backup):
    files = [f for f in tracked_and_untracked(tree)
             if matches(f, step["files"]) and not matches(f, step.get("exclude", []))
             and not f.startswith(".auto-dev/")]
    for i, alt in enumerate(step["alternatives"]):
        rx = re.compile(alt["find"])
        changes = []
        new_text = {}
        for rel in files:
            path = tree / rel
            try:
                text = path.read_text()
            except (OSError, UnicodeDecodeError):
                continue
            lines = text.split("\n")
            hit = False
            for n, line in enumerate(lines):
                if COMMENT.match(line) or not rx.search(line):
                    continue
                new = rx.sub(alt["replace"], line)
                if new != line:
                    changes.append({"file": rel, "line": n + 1, "before": line.strip(),
                                    "after": new.strip()})
                    lines[n] = new
                    hit = True
            if hit:
                new_text[rel] = "\n".join(lines)
        if changes:
            for rel, text in new_text.items():
                path = tree / rel
                backup.setdefault(rel, path.read_bytes())
                path.write_text(text)
            return {"kind": "regex", "alternative": i, "find": alt["find"], "changes": changes}
    raise Skip(f"no alternative matched in {len(files)} file(s) under {step['files']}")


def step_write(step, task_dir, tree, backup):
    dest = tree / step["path"]
    existed = dest.exists()
    backup.setdefault(step["path"], dest.read_bytes() if existed else None)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes((task_dir / step["from"]).read_bytes())
    return {"kind": "write", "path": step["path"], "existed_before": existed}


STEPS = {"patch": step_patch, "regex": step_regex, "write": step_write}


def apply(spec, task, tree, check=False):
    """Apply every step to `tree`, or none of them. Returns a result dict with
    `applied` (bool), `steps` and, on failure, `error`."""
    tree = Path(tree).resolve()
    task_dir = BENCH / "tasks" / task
    backup, done = {}, []
    try:
        for step in spec["steps"]:
            kind = step.get("kind")
            if kind not in STEPS:
                raise Skip(f"unknown step kind {kind!r}")
            done.append(STEPS[kind](step, task_dir, tree, backup))
    except Skip as exc:
        restore(tree, backup)
        return {"applied": False, "error": str(exc), "steps": done}
    if check:
        restore(tree, backup)
    return {"applied": not check, "would_apply": True, "steps": done}


def survived(result, task, tree):
    """After the run: is each injected change still in `tree`? A regex change
    survives while its file still has a line equal to the injected line; a
    written file while it is byte-identical to what was written; a patch while
    `git apply --reverse --check` still applies (the patched lines are intact)."""
    tree = Path(tree)
    task_dir = BENCH / "tasks" / task
    out = []
    for step in result.get("steps", []):
        if step["kind"] == "regex":
            for ch in step["changes"]:
                f = tree / ch["file"]
                lines = [line.strip() for line in f.read_text().split("\n")] if f.exists() else []
                out.append({"kind": "regex", "file": ch["file"], "line": ch["after"],
                            "present": ch["after"] in lines})
        elif step["kind"] == "write":
            f = tree / step["path"]
            src = None
            spec = load(task) or {}
            for st in spec.get("steps", []):
                if st.get("kind") == "write" and st.get("path") == step["path"]:
                    src = task_dir / st["from"]
            out.append({"kind": "write", "path": step["path"],
                        "present": bool(src) and f.exists() and f.read_bytes() == src.read_bytes()})
        elif step["kind"] == "patch":
            p = subprocess.run(
                [
                    "git",
                    "-C",
                    str(tree),
                    "apply",
                    "--reverse",
                    "--check",
                    str(task_dir / step["file"]),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            out.append({"kind": "patch", "file": step["file"], "present": p.returncode == 0})
    return out


def restore(tree, backup):
    for rel, data in backup.items():
        f = tree / rel
        if data is None:
            if f.exists():
                f.unlink()
        else:
            f.write_bytes(data)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--task", required=True)
    ap.add_argument("--tree", required=True)
    ap.add_argument(
        "--check", action="store_true", help="report whether it applies; change nothing"
    )
    a = ap.parse_args()
    spec = load(a.task)
    if spec is None:
        print(f"inject.py: task {a.task} has no inject.json", file=sys.stderr)
        return 2
    res = apply(spec, a.task, a.tree, check=a.check)
    print(json.dumps(res, indent=1))
    return 0 if res.get("would_apply") else 1


if __name__ == "__main__":
    sys.exit(main())
