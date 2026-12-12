#!/usr/bin/env python3
"""Judge which simulated-user replies corrected the agent, for runs that ended before
drive.py did this itself.

corrections.py [RUN_DIR ...] [--runs DIR] [--run ID ...] [--redo] [--dry-run]

A run with --sim-user answers the agent's stops from the task's intent.md. Whether the
agent read the task right the first time shows in those replies: "No, I meant ..." is a
correction, "Yes, that plan is right" isn't. Since 2026-12 drive.py judges each reply
when the run ends (judge_corrections(), the same model as the simulated user, no tools);
this script runs that same judgment on older runs and writes it into their
metrics.json: gates[].sim.corrected and .correction, the cost in correction_cost_usd
(grading, not part of the run's cost). summarize.py then counts `corrections` per run.

Run folders are read as summarize.py reads them: the RUN_DIRs given, or every folder
under --runs (default bench/runs/) whose metrics.json names one of the --run ids. A run
is skipped when it hasn't finished, has no simulated replies, or its task has no
intent.md. A reply already judged is left alone unless --redo. --dry-run says what it
would judge and calls nothing.

Exit 0 when every reply it tried was judged, 1 when the judge failed on one or more
(each is named; run it again), 2 when it could not read a folder it was given.
"""
import argparse
import json
import sys
from pathlib import Path

from drive import judge_corrections
from summarize import finished, read_json

BENCH = Path(__file__).resolve().parent


def task_texts(task):
    folder = BENCH / "tasks" / str(task)
    intent, prompt = folder / "intent.md", folder / "prompt.txt"
    if not intent.is_file() or not prompt.is_file():
        return None, None
    return intent.read_text(), prompt.read_text()


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("dirs", nargs="*", help="run folders (default: the --run ids under --runs)")
    ap.add_argument("--runs", default=str(BENCH / "runs"), help="the folder that holds run folders")
    ap.add_argument("--run", action="append", default=[], help="a run id to include (repeatable)")
    ap.add_argument("--redo", action="store_true", help="judge replies already judged again")
    ap.add_argument("--dry-run", action="store_true", help="say what would be judged; call nothing")
    a = ap.parse_args()
    if a.dirs:
        dirs = [Path(d) for d in a.dirs]
        missing = [str(d) for d in dirs if read_json(d / "metrics.json") is None]
        if missing:
            print(f"corrections.py: no readable metrics.json in {', '.join(missing)}",
                  file=sys.stderr)
            return 2
    else:
        dirs = sorted(p.parent for p in Path(a.runs).glob("*/metrics.json"))
    failed = 0
    for d in dirs:
        m = read_json(d / "metrics.json")
        if a.run and (m or {}).get("run") not in a.run:
            continue
        if not finished(m):
            continue
        sims = [g["sim"] for g in m.get("gates") or []
                if isinstance(g.get("sim"), dict) and g["sim"].get("used") == "sim"]
        todo = [s for s in sims if a.redo or "corrected" not in s]
        intent, prompt = task_texts(m.get("task"))
        if not todo or intent is None:
            continue
        if a.dry_run:
            print(f"{d.name}: would judge {len(todo)} repl{'y' if len(todo) == 1 else 'ies'}")
            continue
        judged = judge_corrections(m, intent, prompt, redo=a.redo)
        (d / "metrics.json").write_text(json.dumps(m, indent=1))
        errors = [s["correction_error"] for s in sims if "correction_error" in s]
        failed += len(errors)
        corrected = sum(1 for s in sims if s.get("corrected"))
        print(f"{d.name}: judged {judged}, {corrected} corrected"
              + (f", {len(errors)} failed: {errors[0]}" if errors else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
