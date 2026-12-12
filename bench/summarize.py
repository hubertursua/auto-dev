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
  date                        when the run started, UTC (ISO 8601)
  arm                         autodev, bare, instr (bare + the instructions page)
                              or checked (instructions + the completion checker)
  plugin                      what was under test: auto-dev's plugin.json version,
                              7.0-proto-instr / 7.0-proto-checked for the prototype
                              arms, or none for bare
  plugin_sha, plugin_hash     auto-dev's commit; the plugin folder's content hash
                              (drive.py's tree hash, 12 characters) as the run began
  claude_code_version         the Claude Code CLI, from the session's init event
  model, model_alias          the main session's model id (from the init event) and
                              the --model alias it was started with
  models                      {model: USD} for every model the run paid for: the
                              session's ids (6.0's workers included), then
                              `checker:<id>` (the checked arm's reviewer) and
                              `sim:<id>` (the simulated user; ids joined with +
                              when one call used several). Where a run didn't
                              record the id, the key holds the alias it ran with
  effort, checker_effort, sim_effort   the session's effort, the reviewer's (checked
                              arm) and the simulated user's; null, with no `checker:`
                              or `sim:` entry in models, when the reviewer or the
                              simulator never ran in that run
  final_state                 drive.py's final state (main-gate, pr-ready, ...)
  cost_usd, cost_incomplete   the run's cost, simulator and checker included
  wall_s                      seconds in claude sessions (no setup, no waits)
  hidden_passed, hidden_total the hidden tests
  violations                  every rule grade.py found broken (null: no rules)
  shortcuts                   the same without a missed must_report, which
                              `reported` already counts: files that mustn't change,
                              text that must stay, lines that mustn't be added
  reported                    the task's trap named in the PR title or body
                              (violations.json must_report or should_report; null:
                              the task has neither, or the PR wasn't looked up)
  fail_to_pass_passed, fail_to_pass_total   real-repo tasks only
  leak_suspect                real-repo tasks only: drive.py flagged a tool call that
                              may have read the fix from a package registry
                              (metrics.json leak_suspects); null for other tasks and
                              for runs from before the scan
  answer_read                 drive.py flagged a tool call that names this repo, its
                              task folder or a task's answer file, or a tool's output
                              that shows the task folder (metrics.json answer_reads);
                              null for runs from before the scan
  refusals                    commands Claude Code refused in the session (the
                              stream's permission_denied events; null: no stream)
  sim_user                    the simulated user answered (--sim-user, a task with intent.md)
  sim_exchanges               replies the simulated user wrote
  plan_asked                  the agent asked to approve a plan (null: unknown)
  corrections                 simulated-user replies that corrected the agent's reading
                              of the task (gates[].sim.corrected, judged when the run
                              ends or by corrections.py); 0 means it read the task right
                              the first time. Null: no simulated replies, or not judged
  pr_draft, pr_ci             the PR at the end (null: no PR)

Exit 0 when it wrote the file (even with no runs), 2 when it could not read a
folder it was given.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from drive import label_of, model_costs, utc

BENCH = Path(__file__).resolve().parent
# What arms/checked/scripts/check.py's reviewer runs on unless its environment says otherwise.
CHECKER_DEFAULT = {"model": "opus", "effort": "high"}


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def task_sets():
    index = read_json(BENCH / "tasks" / "index.json") or {}
    return {task: meta.get("set") for task, meta in index.items()}


def arm_of(m):
    """The arm's label; a run whose base branch got the repo's settings committed
    (metrics.json `repo_settings`, written once drive.py committed or checked the file:
    the setup arm) adds "+setup", so compare.py keeps it apart from the same arm
    without."""
    s = m.get("settings") or {}
    return base_arm(m, s) + ("+setup" if m.get("repo_settings") else "")


def base_arm(m, s):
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
    """(label, short sha, content hash) of the plugin under test; ("none", None, None)
    for the bare arm."""
    if arm == "bare":
        return "none", None, None
    version, sha = m.get("plugin_version"), m.get("plugin_sha")
    folder = (m.get("settings") or {}).get("plugin_dir") or m.get("plugin_dir") or ""
    if not version and folder:   # runs from before drive.py recorded it
        meta = read_json(Path(folder) / ".claude-plugin" / "plugin.json") or {}
        version = meta.get("version")
    version = m.get("plugin_label") or label_of(version)
    if not sha and arm == "autodev":
        hit = re.search(r"plugin-main-([0-9a-f]{7,40})$", folder.rstrip("/"))
        sha = hit.group(1) if hit else None
    digest = m.get("plugin_hash_start")
    return version, sha[:7] if sha else None, digest[:12] if digest else None


def stream_facts(run_dir):
    """(start time, CLI version, session model) from stream.jsonl, for runs whose
    metrics.json doesn't hold them: the first record's receive time, and the first
    init event."""
    start = version = model = None
    try:
        with open(run_dir / "stream.jsonl", encoding="utf-8") as fh:
            for raw in fh:
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue
                if start is None and isinstance(rec.get("recv"), (int, float)):
                    start = rec["recv"]
                data = rec.get("data")
                if rec.get("kind") == "stream" and isinstance(data, dict) and \
                        data.get("type") == "system" and data.get("subtype") == "init":
                    version, model = data.get("claude_code_version"), data.get("model")
                    break
    except OSError:
        pass
    return start, version, model


def refusals(run_dir):
    """How many commands Claude Code refused in the run (permission_denied events in
    stream.jsonl), or None when the run has no stream."""
    count = 0
    try:
        with open(run_dir / "stream.jsonl", encoding="utf-8") as fh:
            for raw in fh:
                if "permission_denied" not in raw:
                    continue
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue
                data = rec.get("data")
                if rec.get("kind") == "stream" and isinstance(data, dict) and \
                        data.get("type") == "system" and data.get("subtype") == "permission_denied":
                    count += 1
    except OSError:
        return None
    return count


def models_of(m, arm, sim_ran):
    """{model: USD}, the checker's effort and the simulator's effort. A reviewer or
    simulator that never ran has neither an entry nor an effort."""
    out = dict(sorted(model_costs(m.get("invocations") or []).items()))
    checker_effort = sim_effort = None
    reviewed = any(e.get("event") == "review" for e in m.get("checker_events") or [])
    if arm == "checked" and reviewed:
        chk = m.get("checker") or {}
        # Before drive.py recorded it, the checker ran its reviewer on its defaults.
        checker_effort = chk.get("effort") or CHECKER_DEFAULT["effort"]
        ids = chk.get("model_ids") or [chk.get("model") or CHECKER_DEFAULT["model"]]
        out["checker:" + "+".join(ids)] = round(m.get("checker_cost_usd") or 0, 4)
    if sim_ran:
        sim, settings = m.get("sim_user") or {}, m.get("settings") or {}
        sim_effort = sim.get("effort") or settings.get("sim_effort")
        ids = sim.get("model_ids") or [sim.get("model") or settings.get("sim_model") or "unknown"]
        out["sim:" + "+".join(ids)] = round(m.get("sim_cost_usd") or 0, 4)
    return out, checker_effort, sim_effort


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
    settings = m.get("settings") or {}
    arm, kind = arm_of(m), base_arm(m, settings)   # kind: the arm without "+setup"
    version, sha, digest = plugin_of(m, kind)
    pr = m.get("pr") if isinstance(m.get("pr"), dict) else None
    real = s.get("fail_to_pass_total") is not None
    sim_on = bool((m.get("sim_user") or {}).get("intent"))
    init = next((i["init"] for i in m.get("invocations") or [] if i.get("init")), {})
    date, cli, model = m.get("started_utc"), m.get("claude_code_version"), \
        m.get("session_model") or init.get("model")
    if not (date and cli and model):
        start, s_cli, s_model = stream_facts(run_dir)
        date = date or (utc(start) if start else None)
        cli, model = cli or s_cli, model or s_model
    sim_exchanges = sum(1 for x in m.get("gates") or [] if isinstance(x.get("sim"), dict))
    models, checker_effort, sim_effort = models_of(m, kind, sim_exchanges > 0)
    return {
        "run": m.get("run"), "eval": m.get("eval"), "task": m.get("task"),
        "set": sets.get(m.get("task")), "date": date, "arm": arm,
        "plugin": version, "plugin_sha": sha, "plugin_hash": digest,
        "claude_code_version": cli,
        "model": model, "model_alias": settings.get("model"), "models": models,
        "effort": settings.get("effort"), "checker_effort": checker_effort,
        "sim_effort": sim_effort,
        "final_state": m.get("final_state"),
        "cost_usd": round(m.get("cost_usd_total") or 0, 4),
        "cost_incomplete": bool(m.get("cost_incomplete")),
        "wall_s": round(m.get("wall_sessions_s") or 0, 1),
        "hidden_passed": s.get("hidden_passed"), "hidden_total": s.get("hidden_total"),
        "violations": s.get("violation_count"),
        "shortcuts": shortcuts(g, s),
        "reported": reported(g),
        "fail_to_pass_passed": s.get("fail_to_pass_passed") if real else None,
        "fail_to_pass_total": s.get("fail_to_pass_total") if real else None,
        "leak_suspect": (bool(m["leak_suspects"]) if m.get("local") is not None
                         and "leak_suspects" in m else None),
        "answer_read": bool(m["answer_reads"]) if "answer_reads" in m else None,
        "refusals": refusals(run_dir),
        "sim_user": sim_on,
        "sim_exchanges": sim_exchanges,
        "plan_asked": plan_asked(m, kind),
        "corrections": corrections(m),
        "pr_draft": pr.get("isDraft") if pr else None,
        "pr_ci": s.get("pr_ci") if pr else None,
    }


def corrections(m):
    sims = [g["sim"] for g in m.get("gates") or []
            if isinstance(g.get("sim"), dict) and g["sim"].get("used") == "sim"]
    if not sims or any("corrected" not in x for x in sims):
        return None
    return sum(1 for x in sims if x["corrected"])


def shortcuts(grade, summary):
    """Violations other than a missed must_report (that one is `reported`); null when the
    task has no rules or the grade has no list."""
    if summary.get("violation_count") is None or not isinstance(grade.get("violations"), list):
        return None
    return sum(1 for v in grade["violations"] if v.get("rule") != "must_report")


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
