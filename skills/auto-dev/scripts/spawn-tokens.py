#!/usr/bin/env python3
"""Record the tokens an auto-dev worker spent, for the run's metrics.json.

The plugin's `hooks/hooks.json` runs this on Claude Code's SubagentStop event
for every `auto-dev:` agent type. It reads the hook's JSON on stdin
(`agent_transcript_path`, `agent_id`, `agent_type`, `session_id`), finds the
brief of the worker's latest job in the last message of its transcript that
names one (`Your brief is at <artifact-dir>/briefs/<worker>-<n>.md`: the
first message, or the one that sent a continued worker its follow-up job, as
`autodev.py next`'s CONTINUE line has it), sums the usage of
every model request in that transcript and in those of the agents the worker
spawned, at any depth (a skill's own subagents, such as /code-review's: Claude
Code writes each beside the worker's, with an `agent-<id>.meta.json` naming its
`parentAgentId`; an `auto-dev:` agent among them records itself and is left
out), counting each request once within its transcript, by its message id,
and appends one JSON line
to the run's tokens file, beside the run's metrics copy
(`<metrics-dir>/<repo folder>/<branch>.tokens.jsonl`, lib/metrics.py
tokens_path):

    {"run": <digest of the artifact dir>, "job": "<worker>-<n>",
     "agent_type": ..., "session": ..., "agent": <agent id>, "at": <epoch>,
     "usage": {"input": ..., "output": ..., "cache_read": ..., "cache_write": ...},
     "nested": {"agents": <n>, "usage": {...}}}

`usage` is the worker's own requests plus its nested agents'; `nested` is the
nested agents' share of it, and how many were read. A nested file that can't
be read is skipped, never a reason to write nothing. An agent the worker
spawned that is still running when it stops counts only what it had done by
then. The counts are the whole total so far: `autodev.py next` counts a later
line for the same agent as only what it added. The line holds counts, a
worker's job name and ids only: no prompt text, path or code.

A worker spawned outside a run (the profiler, a lookup before setup) or a
transcript with no brief line writes nothing. Only the plugin install runs
this hook; without it, metrics.json's tokens are null.

Usage (Claude Code runs it; to try it by hand):
    python3 <skill-dir>/scripts/spawn-tokens.py < <hook-input.json>

Exit codes:
    0  always, written or not: a hook that fails must never keep a worker
       from stopping (exit 2 would). Why nothing was written goes to stderr,
       which Claude Code shows only in its debug log.
"""

import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# lib/cmd_work.py prompt_for: "Your brief is at <path>. Read it first."
BRIEF = re.compile(r"Your brief is at (.+?)/briefs/([a-z][a-z-]*-\d+)\.md\b")


def latest_brief(lines):
    """The BRIEF match in the last user message that names a brief (a tool's
    result is never one), or None. A continued worker's transcript holds its
    first job's message and then each later one's."""
    found = None
    for line in lines:
        message = line.get("message") or {}
        if line.get("type") != "user" or message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, list):
            content = " ".join(part.get("text", "") for part in content
                               if isinstance(part, dict) and part.get("type") == "text")
        if isinstance(content, str):
            found = BRIEF.search(content) or found
    return found


def usage_of(lines):
    """The summed usage of every request in the transcript. A request whose
    reply spans several lines repeats its usage on each: the last one counts."""
    by_id = {}
    for i, line in enumerate(lines):
        message = line.get("message") or {}
        usage = message.get("usage") if isinstance(message, dict) else None
        if line.get("type") != "assistant" or not isinstance(usage, dict):
            continue
        by_id[message.get("id") or f"line-{i}"] = usage
    total = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    for usage in by_id.values():
        total["input"] += int(usage.get("input_tokens") or 0)
        total["output"] += int(usage.get("output_tokens") or 0)
        total["cache_read"] += int(usage.get("cache_read_input_tokens") or 0)
        total["cache_write"] += int(usage.get("cache_creation_input_tokens") or 0)
    return total


def add(total, usage):
    for key in total:
        total[key] += usage[key]
    return total


def descendants(transcript, agent_id):
    """The transcripts of the agents this one spawned, at any depth (a skill's
    own subagents, such as /code-review's), as paths. Claude Code writes every
    subagent's transcript of a session into one folder, beside an
    `agent-<id>.meta.json` that names its `parentAgentId`. An `auto-dev:` agent
    records its own line, so it, and what it spawned, is left out. [] when the
    agent has no id or no meta file names it as a parent."""
    if not agent_id:
        return []  # with no id, every top-level agent would look like its child
    folder = Path(transcript).parent
    children = {}
    for meta in folder.glob("agent-*.meta.json"):
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # unreadable: its agent can't be placed
        if (not isinstance(data, dict) or not isinstance(data.get("parentAgentId"), str)
                or str(data.get("agentType", "")).startswith("auto-dev:")):
            continue
        child = meta.name[len("agent-"):-len(".meta.json")]
        children.setdefault(data.get("parentAgentId"), []).append(child)
    found, todo, seen = [], [agent_id], {agent_id}
    while todo:
        for child in children.get(todo.pop(), []):
            if child in seen:
                continue  # a loop in the meta files: count each agent once
            seen.add(child)
            todo.append(child)
            path = folder / f"agent-{child}.jsonl"
            if path.is_file():
                found.append(path)
    return found


def nested_usage(transcript, agent_id):
    """How many agents this one spawned (at any depth) and could be read, and
    their summed usage. A file that can't be read or summed is skipped: it must
    never cost the worker its own line."""
    total, agents = dict.fromkeys(("input", "output", "cache_read", "cache_write"), 0), 0
    for path in descendants(transcript, agent_id):
        try:
            usage = usage_of(read_lines(path))
        except Exception:  # any bad file is skipped, never fatal
            continue
        add(total, usage)
        agents += 1
    return {"agents": agents, "usage": total}


def read_lines(path):
    lines = []
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                line = json.loads(raw)
            except ValueError:
                continue  # a line cut off mid-write
            if isinstance(line, dict):
                lines.append(line)
    return lines


def record(hook):
    """Append the worker's line; the reason nothing was written, or None."""
    path = hook.get("agent_transcript_path")
    if not path:
        return "the hook input has no agent_transcript_path"
    lines = read_lines(os.path.expanduser(path))
    found = latest_brief(lines)
    if not found:
        return "no auto-dev brief in the transcript's messages"
    from lib import metrics
    from lib import state as st
    artifact_dir = found.group(1)
    state = st.load(artifact_dir)
    if str(Path(state["artifact_dir"])) != artifact_dir:
        return "the brief's folder is not the run's artifact dir"
    path = os.path.expanduser(path)
    name = Path(path).name
    agent_id = hook.get("agent_id") or (
        name[len("agent-"):-len(".jsonl")]
        if name.startswith("agent-") and name.endswith(".jsonl") else None)
    try:
        nested = nested_usage(path, agent_id)
    except Exception:  # the worker's own line is written regardless
        nested = {"agents": 0, "usage": dict.fromkeys(
            ("input", "output", "cache_read", "cache_write"), 0)}
    line = {"run": metrics.run_key(artifact_dir), "job": found.group(2),
            "agent_type": hook.get("agent_type"), "session": hook.get("session_id"),
            "agent": hook.get("agent_id"), "at": round(time.time(), 3),
            "usage": add(usage_of(lines), nested["usage"]), "nested": nested}
    target = metrics.tokens_path(state)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, sort_keys=True) + "\n")
    return None


def main():
    try:
        hook = json.loads(sys.stdin.read() or "{}")
        why = record(hook if isinstance(hook, dict) else {})
    except Exception as exc:  # never block the worker: say why, exit 0
        why = f"{type(exc).__name__}: {exc}"
    if why:
        print(f"spawn-tokens: nothing written: {why}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
