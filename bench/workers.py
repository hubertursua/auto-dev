#!/usr/bin/env python3
"""workers.py <run dir>... : per-worker turns, output tokens and reads for bench runs.

Reads Claude Code's own subagent transcripts for each run (under
~/.claude/projects/<the run's clone path, sanitized>/*/subagents/), which carry
each model message's final output_tokens (stream.jsonl only has the first
chunk). Writes <run dir>/workers.json and prints one line per spawn, then the
totals by worker. drive.py runs it after every run; run it by hand on older
runs. Worker wall time tracks output tokens (about 104 tok/s), so out_tok is
the number to compare between arms.
"""
import collections
import datetime
import glob
import json
import os
import re
import sys
from pathlib import Path

PROJECTS = Path(os.path.expanduser("~/.claude/projects"))


def ts(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def project_glob(metrics):
    """The projects dir for the run's clone: Claude Code names it after the
    session's cwd with every non-alphanumeric character replaced by '-'."""
    cwd = metrics.get("clone") or ""
    if cwd:
        return re.sub(r"[^A-Za-z0-9]", "-", cwd)
    return f"*{metrics['run']}-e{metrics['eval']}-*"


def cat_path(p, plugin):
    if plugin and p.startswith(plugin):
        for part in ("templates", "references", "scripts", "agents"):
            if f"/{part}/" in p:
                return f"plugin:{part}"
        return "plugin:other"
    if "/.auto-dev/briefs/" in p:
        return "brief"
    if "/.auto-dev/" in p:
        return "autodev-artifact"
    if re.search(r"/(test|tests|__tests__)/", p) or ".test." in p:
        return "repo:test"
    if "/src/" in p:
        return "repo:src"
    return "repo:other"


def spawn(f, plugin):
    meta_path = f[:-6] + ".meta.json"
    meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
    worker = meta.get("agentType", "?").replace("auto-dev:auto-dev-", "")
    msgs, tools = collections.OrderedDict(), {}
    first = last = last_t = None
    tool_time = 0.0
    for line in open(f):
        r = json.loads(line)
        if "timestamp" not in r:
            continue
        t = ts(r["timestamp"])
        first = first or t
        last = t
        m = r.get("message") or {}
        if r.get("type") == "assistant":
            d = msgs.setdefault(m.get("id"), {"start": last_t, "end": t, "out": 0,
                                              "blocks": [], "in": {}})
            d["end"] = t
            d["out"] = max(d["out"], (m.get("usage") or {}).get("output_tokens") or 0)
            d["in"] = m.get("usage") or {}
            for b in m.get("content", []):
                d["blocks"].append(b)
                if b.get("type") == "tool_use":
                    tools[b["id"]] = (t, b)
        if r.get("type") == "user" and isinstance(m.get("content"), list):
            for b in m["content"]:
                if b.get("type") == "tool_result" and b.get("tool_use_id") in tools:
                    t0, tb = tools[b["tool_use_id"]]
                    tool_time += t - t0
                    tb["_dur"] = t - t0
        if r.get("type") in ("user", "assistant"):
            last_t = t
    reads, writes, bash, names = collections.Counter(), [], 0, collections.Counter()
    for d in msgs.values():
        for b in d["blocks"]:
            if b.get("type") != "tool_use":
                continue
            n, i = b["name"], b.get("input", {})
            names[n] += 1
            if n == "Read":
                reads[cat_path(i.get("file_path", ""), plugin)] += 1
            elif n in ("Write", "Edit", "MultiEdit"):
                writes.append(len(i.get("content", "") or i.get("new_string", "")))
            elif n == "Bash":
                bash += 1
            elif n in ("Grep", "Glob"):
                reads["search"] += 1
    dur = (last - first) if first else 0
    return {"worker": worker, "file": os.path.basename(f), "dur_s": round(dur),
            "turns": len(msgs), "out_tok": sum(d["out"] for d in msgs.values()),
            "model_s": round(dur - tool_time), "tool_s": round(tool_time),
            "tools": dict(names), "reads": dict(reads), "write_chars": sum(writes),
            "bash": bash}


def report(run_dir):
    run_dir = Path(run_dir)
    metrics = json.load(open(run_dir / "metrics.json"))
    plugin = metrics.get("plugin_dir") or ""
    # drive.py copies each run's transcripts into <run dir>/transcripts/ (Claude
    # Code deletes its own after 30 days); older runs read them in place.
    kept = run_dir / "transcripts"
    pattern = str(kept) if kept.is_dir() else str(PROJECTS / project_glob(metrics))
    files = sorted(glob.glob(f"{pattern}/*/subagents/agent-*.jsonl")
                   + glob.glob(f"{pattern}/*/subagents/*/agent-*.jsonl"))
    spawns = [spawn(f, plugin) for f in files]
    totals = {}
    for s in spawns:
        t = totals.setdefault(s["worker"], {"spawns": 0, "dur_s": 0, "out_tok": 0})
        t["spawns"] += 1
        t["dur_s"] += s["dur_s"]
        t["out_tok"] += s["out_tok"]
    out = {"run": run_dir.name, "transcripts": pattern, "spawns": spawns, "by_worker": totals}
    (run_dir / "workers.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"== {run_dir.name}: {len(spawns)} spawns")
    for s in spawns:
        print(f"  {s['worker']:28} dur={s['dur_s']:5} turns={s['turns']:3} out={s['out_tok']:6} "
              f"tool={s['tool_s']:4} bash={s['bash']:3} wchars={s['write_chars']:6} {s['reads']}")
    for w, t in sorted(totals.items(), key=lambda kv: -kv[1]["out_tok"]):
        print(f"  TOTAL {w:22} spawns={t['spawns']:2} dur={t['dur_s']:5} out={t['out_tok']:7}")
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    for d in sys.argv[1:]:
        report(d)
