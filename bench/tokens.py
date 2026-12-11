#!/usr/bin/env python3
"""tokens.py <run dir>... : a run's tokens, counted the same way for every version.

Reads the transcripts drive.py keeps in <run dir>/transcripts/: each session's
<sid>.jsonl (the orchestrator) and <sid>/subagents/agent-<id>.jsonl with its
agent-<id>.meta.json. A request whose reply spans several lines repeats its
usage on each, so each message id counts once (its last line). A subagent that
is not an auto-dev worker (a /code-review helper, say) counts toward the
nearest auto-dev worker above it (parentAgentId), as `nested`.

Writes <run dir>/tokens.json and prints a table. When the run kept auto-dev's
own metrics.json (6.0's format 2: final-autodev/metrics.json), it adds that
file's `tokens.total` and how far it is from the transcript count of the
workers, the end-to-end check of the SubagentStop hook.

Exit 0, or 2 when a run dir has no transcripts.
"""
import json
import sys
from pathlib import Path

KEYS = ("input", "output", "cache_read", "cache_write")


def zero():
    return dict.fromkeys(KEYS, 0)


def usage_of(path):
    by_id = {}
    with open(path, encoding="utf-8") as fh:
        for i, raw in enumerate(fh):
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            msg = line.get("message") if isinstance(line, dict) else None
            usage = msg.get("usage") if isinstance(msg, dict) else None
            if line.get("type") != "assistant" or not isinstance(usage, dict):
                continue
            by_id[msg.get("id") or f"line-{i}"] = usage
    total = zero()
    for u in by_id.values():
        total["input"] += int(u.get("input_tokens") or 0)
        total["output"] += int(u.get("output_tokens") or 0)
        total["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
        total["cache_write"] += int(u.get("cache_creation_input_tokens") or 0)
    return total


def add(a, b):
    for k in KEYS:
        a[k] += b[k]
    return a


def report(run_dir):
    run_dir = Path(run_dir)
    kept = run_dir / "transcripts"
    if not kept.is_dir():
        print(f"tokens.py: {run_dir} has no transcripts/", file=sys.stderr)
        return None
    orchestrator, workers, agents = zero(), {}, {}
    for f in sorted(kept.glob("*.jsonl")):
        add(orchestrator, usage_of(f))
    for f in sorted(kept.glob("*/subagents/**/agent-*.jsonl")):
        aid = f.name[len("agent-"):-len(".jsonl")]
        meta_path = f.with_name(f"agent-{aid}.meta.json")
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        agents[aid] = {"type": str(meta.get("agentType") or "?"),
                       "parent": meta.get("parentAgentId"), "usage": usage_of(f)}

    def owner(aid, seen=()):
        a = agents.get(aid)
        if a is None or aid in seen:
            return None
        if a["type"].startswith("auto-dev:"):
            return a["type"].replace("auto-dev:auto-dev-", "")
        return owner(a["parent"], seen + (aid,)) if a["parent"] else None

    for aid, a in agents.items():
        name = owner(aid)
        own = a["type"].startswith("auto-dev:")
        key = name or f"(other) {a['type']}"
        w = workers.setdefault(key, {"spawns": 0, "nested_agents": 0, "own": zero(),
                                     "nested": zero()})
        if own:
            w["spawns"] += 1
            add(w["own"], a["usage"])
        else:
            w["nested_agents"] += 1
            add(w["nested"], a["usage"])
    for w in workers.values():
        w["total"] = add(dict(w["own"]), w["nested"])
    worker_total = zero()
    for w in workers.values():
        add(worker_total, w["total"])
    out = {"run": run_dir.name, "orchestrator": orchestrator, "workers": workers,
           "workers_total": worker_total,
           "total": add(dict(orchestrator), worker_total)}
    try:
        m = json.loads((run_dir / "final-autodev" / "metrics.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        m = None
    if isinstance(m, dict) and isinstance(m.get("tokens"), dict):
        t = m["tokens"]
        out["autodev_metrics"] = {"total": t.get("total"), "measured": t.get("measured"),
                                  "unmeasured": t.get("unmeasured")}
        auto_dev_only = zero()
        for name, w in workers.items():
            if not name.startswith("(other)"):
                add(auto_dev_only, w["total"])
        if isinstance(t.get("total"), dict):
            out["autodev_metrics"]["diff_vs_transcripts"] = {
                k: (t["total"].get(k) or 0) - auto_dev_only[k] for k in KEYS}
    (run_dir / "tokens.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"== {run_dir.name}")
    print(f"  {'who':28} {'spawns':>6} {'nested':>6} {'input':>9} {'output':>9} "
          f"{'cache_rd':>11} {'cache_wr':>10}")
    rows = [("orchestrator", "", "", orchestrator)] + [
        (n, w["spawns"], w["nested_agents"], w["total"])
        for n, w in sorted(workers.items(), key=lambda kv: -kv[1]["total"]["output"])]
    rows.append(("TOTAL", "", "", out["total"]))
    for n, s, k, u in rows:
        print(f"  {n:28} {s!s:>6} {k!s:>6} {u['input']:9} {u['output']:9} "
              f"{u['cache_read']:11} {u['cache_write']:10}")
    if "autodev_metrics" in out:
        print(f"  auto-dev metrics.json tokens: {json.dumps(out['autodev_metrics'])}")
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    results = [report(d) for d in sys.argv[1:]]
    sys.exit(2 if any(r is None for r in results) else 0)
