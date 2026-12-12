#!/usr/bin/env python3
"""Gather each run's plan brief into one Markdown sheet for a person to judge.

briefs.py [RUN_DIR ...] [--runs DIR] [--run ID ...] [--out FILE]

Whether a brief tells its reader enough to approve or reject a plan is a person's
judgment, so this script scores nothing. For each finished run it takes, in order:

  1. auto-dev/BRIEF.md in the run folder (drive.py copies `.auto-dev/BRIEF.md` there
     when the run ends, as the 7.0 page writes it);
  2. otherwise the text the simulated user saw at its first plan (metrics.json
     gates[] with sim.plan): the message the agent stopped with (the invocation's
     last_text, its last 12,000 characters, fuller than the gate's 4,000), or, where
     the driver built that text itself (6.0's post-plan gate: its summary, PLAN.md
     and the question), the gate's `asked`;
  3. otherwise the agent's first stop, or "(no stop)".

When the simulated user corrected the agent at its first plan (gates[].sim.corrected,
from drive.py's judge or corrections.py), the brief above is the one written after the
correction, so the sheet shows instead the first plan message as the user saw it and
the user's reply, then, folded, the final brief: BRIEF.md, or without one the last plan
message, or nothing when there was no later plan. The first brief is the one to judge:
it is the brief a person would have had to catch the misreading from.

The sheet groups runs by task: the task's prompt (bench/tasks/<task>/prompt.txt), then
each run's brief with its word count and blanks to fill in: could you approve or reject
the plan from this alone, what was missing, what was too much. It adds no path of its
own (the prompt comes from the task folder, not from the run, whose prompt names the
clone), but it quotes the brief as written, which may name one.

Run folders are read as summarize.py reads them: the RUN_DIRs given, or every folder
under --runs (default bench/runs/) whose metrics.json names one of the --run ids. A run
that hasn't finished is left out and named on stderr.

Exit 0 when it wrote the sheet (even with no runs), 2 when it could not read a folder it
was given.
"""
import argparse
import sys
from pathlib import Path

from drive import gate_message
from summarize import arm_of, finished, read_json

BENCH = Path(__file__).resolve().parent


def brief_of(run_dir, m):
    """(text, where it came from) for one run."""
    path = run_dir / "auto-dev" / "BRIEF.md"
    if path.is_file():
        return path.read_text().strip(), "BRIEF.md"
    gates = [g for g in m.get("gates") or [] if isinstance(g, dict)]
    plan = [g for g in gates if isinstance(g.get("sim"), dict) and g["sim"].get("plan")]
    for gate, where in ((plan[0] if plan else None, "plan message"),
                        (gates[0] if gates else None, "first stop")):
        if gate is None:
            continue
        text = gate_message(m, gate)
        if text.strip():
            return text.strip(), where
    return "", "no stop"


def first_corrected(run_dir, m):
    """When the user corrected the agent at its first plan: (the first plan message, the
    reply that corrected it, (final brief, where it came from) or None). Else None."""
    gates = [g for g in m.get("gates") or [] if isinstance(g, dict)]
    plan = [g for g in gates if isinstance(g.get("sim"), dict) and g["sim"].get("plan")]
    if not plan or not plan[0]["sim"].get("corrected"):
        return None
    first = gate_message(m, plan[0]).strip()
    reply = str(plan[0]["sim"].get("reply") or "").strip()
    path = run_dir / "auto-dev" / "BRIEF.md"
    if path.is_file():
        final = (path.read_text().strip(), "BRIEF.md")
    elif len(plan) > 1:
        final = (gate_message(m, plan[-1]).strip(), "last plan message")
    else:
        final = None
    return first, reply, final


def prompt_of(task):
    path = BENCH / "tasks" / str(task) / "prompt.txt"
    return path.read_text().strip() if path.is_file() else "(no prompt.txt)"


def quote(text):
    return "\n".join("> " + line if line else ">" for line in text.splitlines())


def sheet(runs):
    """The Markdown sheet for [(run_dir, metrics)]."""
    ask = ("For each brief: could you approve or reject the plan from this alone? "
           "What was missing, and what was too much?")
    out = ["# Plan briefs to judge", "", ask, ""]
    by_task = {}
    for run_dir, m in runs:
        by_task.setdefault(m.get("task"), []).append((run_dir, m))
    for task in sorted(by_task, key=str):
        out += [f"## {task}", "", "<details><summary>The task as the agent got it</summary>",
                "", quote(prompt_of(task)), "", "</details>", ""]
        for run_dir, m in sorted(by_task[task],
                                 key=lambda x: (arm_of(x[1]), x[1].get("eval") or 0)):
            text, where = brief_of(run_dir, m)
            words = len(text.split())
            out += [f"### {arm_of(m)} · e{m.get('eval')} · {m.get('run')}", ""]
            corrected = first_corrected(run_dir, m)
            if corrected:
                first, reply, final = corrected
                out += [f"*First brief, as the user saw it ({len(first.split())} words)*",
                        "", quote(first) if first else "> (none)", "",
                        "*The user's reply*", "", quote(reply) if reply else "> (none)", ""]
                if final:
                    out += [(f"<details><summary>Final brief, after the correction "
                             f"({final[1]}, {len(final[0].split())} words)</summary>"), "",
                            quote(final[0]) if final[0] else "> (none)", "", "</details>", ""]
                out += ["- **From the first brief, could you have caught the misreading?** ",
                        "- **Could you approve or reject from the first brief alone?** "]
            else:
                out += [f"*{where}, {words} words*", "",
                        quote(text) if text else "> (none)", "",
                        "- **Could you approve or reject from this alone?** "]
            out += [
                    "- **Missing:** ",
                    "- **Too much:** ", ""]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("dirs", nargs="*", help="run folders (default: the --run ids under --runs)")
    ap.add_argument("--runs", default=str(BENCH / "runs"), help="the folder that holds run folders")
    ap.add_argument("--run", action="append", default=[], help="a run id to include (repeatable)")
    ap.add_argument("--out", help="write the sheet here as well as to stdout")
    a = ap.parse_args()
    if a.dirs:
        dirs = [Path(d) for d in a.dirs]
        missing = [str(d) for d in dirs if not (d / "metrics.json").is_file()]
        if missing:
            print(f"briefs.py: no metrics.json in {', '.join(missing)}", file=sys.stderr)
            return 2
    else:
        dirs = sorted(p.parent for p in Path(a.runs).glob("*/metrics.json"))
    runs, skipped = [], []
    for d in dirs:
        m = read_json(d / "metrics.json")
        if a.run and (m or {}).get("run") not in a.run:
            continue
        if not finished(m):
            skipped.append(d.name)
            continue
        runs.append((d, m))
    text = sheet(runs)
    sys.stdout.write(text)
    if a.out:
        Path(a.out).write_text(text)
    if skipped:
        print(f"briefs.py: left out {len(skipped)} unfinished: {', '.join(skipped)}",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
