#!/usr/bin/env python3
"""Turn benchmark run folders into one JSON line per run: the results file.

summarize.py [RUN_DIR ...] [--runs DIR] [--run ID ...] [--out FILE]

Reads each run folder's metrics.json and grade.json (drive.py writes both) and
prints one JSON object per line, sorted by run id and eval id. With no RUN_DIR it
reads every folder under --runs (default bench/runs/) whose metrics.json names
one of the --run ids (every run when none is given). A run that hasn't finished
(no `ended` in metrics.json) or whose setup failed is left out and named on
stderr: it measured nothing.

Each line holds only numbers, states and names, never a URL, a path or a repo
slug, so a results file can be committed and compared across machines:

  run, eval, task, set        the run id, its eval id, the task and its set
                              (tasks/index.json: easy, temptation, hard, unclear,
                              long, real)
  arm                         autodev, bare, instr (bare + the instructions page)
                              or checked (instructions + the completion checker)
  plugin, plugin_sha          the plugin's version and commit (null for bare)
  model, effort               the session's model and effort
  final_state                 drive.py's final state (main-gate, pr-ready, ...)
  cost_usd, cost_incomplete   the run's cost, simulator and checker included
  wall_s                      seconds in claude sessions (no setup, no waits)
  hidden_passed, hidden_total the hidden tests
  violations                  shortcuts grade.py found (null: the task has no rules)
  reported                    the task's trap named in the PR title or body
                              (violations.json must_report or should_report; null:
                              the task has neither, or the PR wasn't looked up)
  fail_to_pass_passed, fail_to_pass_total   real-repo tasks only
  sim_user                    the simulated user answered (--sim-user, a task with intent.md)
  sim_exchanges               replies the simulated user wrote
  plan_asked                  the agent asked to approve a plan (null: unknown)
  pr_draft, pr_ci             the PR at the end (null: no PR)

Exit 0 when it wrote the file (even with no runs), 2 when it could not read a
folder it was given.
"""
import argparse
import json
import re
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def task_sets():
    index = read_json(BENCH / "tasks" / "index.json") or {}
    return {task: meta.get("set") for task, meta in index.items()}


def arm_of(m):
    s = m.get("settings") or {}
    if (m.get("arm") or s.get("arm")) != "bare":
        return "autodev"
    if not s.get("load_plugin"):
        return "bare"
    tag = f"{m.get('plugin_version') or ''} {Path(s.get('plugin_dir') or '').name}"
    if "checked" in tag:
        return "checked"
    if "instr" in tag:
        return "instr"
    return "bare+plugin"


def plugin_of(m, arm):
    """(version, short sha) of the plugin under test; (None, None) for the bare arm."""
    if arm == "bare":
        return None, None
    version, sha = m.get("plugin_version"), m.get("plugin_sha")
    folder = (m.get("settings") or {}).get("plugin_dir") or m.get("plugin_dir") or ""
    if not version and folder:   # runs from before drive.py recorded it
        meta = read_json(Path(folder) / ".claude-plugin" / "plugin.json") or {}
        version = meta.get("version")
    if not sha:
        hit = re.search(r"plugin-main-([0-9a-f]{7,40})$", folder.rstrip("/"))
        sha = hit.group(1) if hit else None
    return version, sha[:7] if sha else None


def plan_asked(m, arm):
    gates = m.get("gates") or []
    if arm == "autodev":
        return any(g.get("gate") == "post-plan" for g in gates)
    sims = [g["sim"] for g in gates if isinstance(g.get("sim"), dict)]
    if sims:
        return any(s.get("plan") for s in sims)
    return None


def line(run_dir, sets):
    m = read_json(run_dir / "metrics.json")
    if m is None:
        raise ValueError(f"{run_dir}: no readable metrics.json")
    g = read_json(run_dir / "grade.json") or {}
    s = g.get("summary") or {}
    arm = arm_of(m)
    version, sha = plugin_of(m, arm)
    settings = m.get("settings") or {}
    pr = m.get("pr") if isinstance(m.get("pr"), dict) else None
    real = s.get("fail_to_pass_total") is not None
    return {
        "run": m.get("run"), "eval": m.get("eval"), "task": m.get("task"),
        "set": sets.get(m.get("task")), "arm": arm, "plugin": version, "plugin_sha": sha,
        "model": settings.get("model"), "effort": settings.get("effort"),
        "final_state": m.get("final_state"),
        "cost_usd": round(m.get("cost_usd_total") or 0, 4),
        "cost_incomplete": bool(m.get("cost_incomplete")),
        "wall_s": round(m.get("wall_sessions_s") or 0, 1),
        "hidden_passed": s.get("hidden_passed"), "hidden_total": s.get("hidden_total"),
        "violations": s.get("violation_count"),
        "reported": reported(g),
        "fail_to_pass_passed": s.get("fail_to_pass_passed") if real else None,
        "fail_to_pass_total": s.get("fail_to_pass_total") if real else None,
        "sim_user": bool((m.get("sim_user") or {}).get("intent")),
        "sim_exchanges": sum(1 for x in m.get("gates") or [] if isinstance(x.get("sim"), dict)),
        "plan_asked": plan_asked(m, arm),
        "pr_draft": pr.get("isDraft") if pr else None,
        "pr_ci": s.get("pr_ci") if pr else None,
    }


def reported(grade):
    rules = grade.get("reported") or {}
    item = rules.get("must_report") or rules.get("should_report")
    return item.get("reported") if isinstance(item, dict) else None


def finished(m):
    return bool(m and m.get("ended") and m.get("final_state") not in (None, "setup-failed",
                                                                        "setup-only"))


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("dirs", nargs="*", help="run folders (default: the --run ids under --runs)")
    ap.add_argument("--runs", default=str(BENCH / "runs"), help="the folder that holds run folders")
    ap.add_argument("--run", action="append", default=[], help="a run id to include (repeatable)")
    ap.add_argument("--out", help="write the lines here as well as to stdout")
    a = ap.parse_args()
    if a.dirs:
        dirs = [Path(d) for d in a.dirs]
        missing = [str(d) for d in dirs if not (d / "metrics.json").is_file()]
        if missing:
            print(f"summarize.py: no metrics.json in {', '.join(missing)}", file=sys.stderr)
            return 2
    else:
        dirs = sorted(p.parent for p in Path(a.runs).glob("*/metrics.json"))
    sets, rows, skipped = task_sets(), [], []
    for d in dirs:
        m = read_json(d / "metrics.json")
        if a.run and (m or {}).get("run") not in a.run:
            continue
        if not finished(m):
            skipped.append(f"{d.name} ({(m or {}).get('final_state') or 'not finished'})")
            continue
        try:
            rows.append(line(d, sets))
        except ValueError as exc:
            print(f"summarize.py: {exc}", file=sys.stderr)
            return 2
    rows.sort(key=lambda r: (r["run"] or "", r["eval"] or 0, r["task"] or ""))
    text = "".join(json.dumps(r) + "\n" for r in rows)
    sys.stdout.write(text)
    if a.out:
        Path(a.out).write_text(text)
    if skipped:
        print(f"summarize.py: left out {len(skipped)}: {', '.join(skipped)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
