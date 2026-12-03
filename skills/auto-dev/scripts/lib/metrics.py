"""The run's metrics: `.auto-dev/metrics.json`, and a copy outside the worktree.

`next` writes both whenever it completes a run's step (exit 3) or stops it
(exit 4), so the numbers the pipeline's guesses are tuned against (the
checkpoint's event count, the risk re-check's size thresholds, the iteration
budget) can be read once runs end, even after the worktree is removed.

Most counts are derived from state.json and the review files when the file is
written. What state would forget is kept as it happens, in optional keys:
`stops` and `stop_shown` (note_stop / clear_stop, called by `next`),
`refusals` (cmd_work.record_job), a brief's `resent` (cmd_next.pending_briefs)
and the risk re-check's `files` / `lines`. `held_back` is the held-back
checks experiment's numbers (lib/held_back.py), null on a run without it: how
many were written, how many failed the first time they gave a result while
every committed check of the condition passed (`failed_alone`), how many of those
the verifier's own probe caught too (`probe_caught`), and each coder or fixer
briefed after they existed, with whether their folder was out of the worktree.

Format 2 adds time and tokens. `spawns.list` has one entry per attempt: each
time a brief was sent out (its first send, then each time `next` sent it out
again with no result), with its worker, mode, brief number, attempt (counted
along a job's retries: a refused result's or a capped worker's re-spawn is the
next attempt), when it started, its seconds and how it ended (`accepted` or
`refused` by `record`, `no result` when it was sent out again or replaced
without one, `stopped` when `next` stopped the run on it (sent out too often
with no result, or a capped worker's second miss), `open` while it is out).
Its seconds run from the send to when its result was recorded, to the send
that replaced it, or to the stop that ended it, so the user's time to answer a
stop is not a worker's. That is the time between two `next` calls, which is
what the script can see: it includes the orchestrator's own turn, and for
workers spawned together, the slowest one's wait. `spawns.seconds` sums them
by worker (parallel spawns each count in full). `gates.list` has each answered
gate (lib/cmd_state.gate) with the seconds from `next` first asking it
(state["asked"]) to the answer, null for a gate answered without being asked;
a spawn or a stop between two asks clears the stamp, so the wait starts at the
later ask; `time` has the run's seconds from its creation to this write, with
and without the gates' waits. A stop's question is not timed.

A follow-up job `next` offered to the worker that did the job before it (a
CONTINUE line) is a spawn like any other. Its first attempt names that job
(`continues`), and `continued` says whether it went there: true when its
tokens line names the same agent as that job's, false when another, null when
it wasn't offered or no line tells. `spawns.continued` counts them.

Tokens come from the plugin's SubagentStop hook (scripts/spawn-tokens.py),
which appends one line per stopped auto-dev worker to the run's tokens file,
beside its metrics copy (tokens_path): the worker's job and the cumulative
usage in its transcript and in those of the agents it spawned (a skill's own
subagents, such as /code-review's; the line's `nested` says how much of it
theirs is, and metrics.json reads only the sum). Each line counts toward the latest attempt of that
job sent out no later than the line (and none after the job's last attempt
ended); a line for an agent seen before counts only what it added since. An
attempt with no line has `tokens` null, never an estimate: without the plugin
install there is no hook, so every attempt is null.
`tokens.by_worker` and `tokens.total` sum the measured attempts (`measured`,
`unmeasured` say how many of each), and are null when none was measured.

Three blocks hold the numbers that decide whether a later release folds a
worker away (each fold is kept only if these numbers say it costs nothing).
`panel` is the high-risk review panel's findings per slot, from each pass's
findings.md, JUDGMENT.md and CODE_REVIEW.before.md (judgment.build run again
on them) and CODE_REVIEW.md for the re-votes' outcomes: each pass with how
many reviewers finished (`list`); per slot (R1..R3) the findings it raised,
the judged findings it raised that the judge kept (said they hold: must-fix,
advisory, or still pending a re-vote), the judged findings no other slot
raised (`alone`) and those of them the judge said hold, a pending re-vote
counted as kept (`alone_kept`); and the re-votes: findings put to one,
decided, and moved to must-fix (`changed`: without the re-vote a lone finding
stays advisory). `alone` and `alone_kept` count passes where all three
reviewers finished only: on a short-handed pass a finding can be lone because
a panelist never read the code, so those go to `short` instead. It is null
on a run with no panel pass (a standard-risk run); a pass whose files can't
be read again is counted in `unread`, not guessed. `ci_triage` lists each CI triage by the
triager: its class (null when it gave none), seconds and tokens (its job's
attempts, retries included), and for a CODE triage the coder spawns of the
correction it led to (`with_review` when that correction also carried a
review pass's findings). `lookups` lists each lookup by who asked:
`saved_profile` (the gate-tool check `next --repo` asks before the run
exists, from profile-origin.json's `lookups`: its seconds from the first send
to when setup read the result; tokens null, as no run existed for the hook to
find) or `orchestrator` (a `brief lookup` in the run). A lookup briefed with
--out before the run exists is recorded nowhere, so it is not counted.

What each block decides, so a later release need not guess (each fold is its
own PR, kept only if the measured set of runs holds; the thresholds are
starting points, to change with the data):
- One reviewer with three lenses in place of the panel: try it when, across
  at least 20 high-risk runs, under 1 run in 10 has a finding only one slot
  raised that the judge kept (`panel.alone_kept`); leave the panel when such
  findings are kept often, since then it finds what one reader misses.
- The coder reads red CI itself, without the triager: try it when most
  triages return CODE and the triager's seconds are a large share of the
  correction's; leave it when the other classes are common (they never reach
  the coder) or the saving is small. The triager has no write access and
  reads untrusted text, which is worth some seconds.
- A script answers the saved-profile lookup: try it when that lookup is most
  of the lookups and its fixed question can be answered from the profile and
  the repo's files; leave it when its answers vary in ways a script can't
  tell apart.

Every key is always present; a value that could not be measured is null.

The file holds counts, times, worker names, round ids and texts, and stop rule
texts only: no task text, path or code.
"""

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import artifacts as art
from . import held_back, judgment
from . import state as st

FILE = "metrics.json"
FORMAT = 2
# The token counts a line of the tokens file carries (scripts/spawn-tokens.py).
TOKEN_KEYS = ("input", "output", "cache_read", "cache_write")
UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
# How write() begins the line for a copy it could not write.
COPY_NOT_WRITTEN = "metrics copy not written"


def metrics_dir():
    """The per-user folder the copies go to: $AUTO_DEV_METRICS_DIR, else
    $XDG_CONFIG_HOME/auto-dev/metrics, else ~/.config/auto-dev/metrics (the
    saved profiles' order, profile-path.py)."""
    explicit = os.environ.get("AUTO_DEV_METRICS_DIR")
    if explicit:
        return Path(explicit).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "auto-dev" / "metrics"


def safe(segment):
    """`segment` as one path segment: each character other than a letter, a
    digit, `.`, `_` or `-` becomes `-`, and no leading dot, so it can't climb
    out of the folder."""
    return UNSAFE.sub("-", str(segment or "")).lstrip(".") or "run"


def saved_path(state):
    """Where the run's metrics copy goes: <metrics-dir>/<repo folder>/<branch>.json."""
    return metrics_dir() / safe(state["repo"].get("name")) / (safe(state.get("branch"))
                                                              + ".json")


def tokens_path(state):
    """The run's tokens file, beside its metrics copy: <branch>.tokens.jsonl."""
    copy = saved_path(state)
    return copy.with_name(copy.stem + ".tokens.jsonl")


def run_key(artifact_dir):
    """The run's key in the tokens file: a digest of its artifact dir as the
    briefs name it, so the file holds no path."""
    return hashlib.sha256(str(artifact_dir).encode("utf-8")).hexdigest()[:16]


def epoch(stamp):
    """An ISO time as seconds since the epoch; None when it isn't one."""
    try:
        return datetime.fromisoformat(str(stamp)).timestamp()
    except (TypeError, ValueError):
        return None


def tally(items, key):
    counts = {}
    for item in items:
        name = key(item)
        counts[name] = counts.get(name, 0) + 1
    return counts


def build(state, ad):
    """The metrics of the run as `state` and the review files in `ad` stand.
    Read-only; every key is always there."""
    ad = Path(ad)
    first = st.first_open_phase(state)
    written = st.now()
    spawns = {}
    for b in state.get("briefs") or []:
        spawns[b["worker"]] = spawns.get(b["worker"], 0) + 1 + int(b.get("resent", 0) or 0)
    attempts_ = attempts(state, token_lines(state))
    gates_ = gate_waits(state)
    budget = state.get("budget") or {}
    spends = budget.get("spends") or []
    stops = state.get("stops") or []
    refusals = state.get("refusals") or []
    return {
        "metrics": FORMAT,
        "written": written,
        "run": {"state": st.run_state(state), "phase": first[0] if first else None,
                "size": state.get("size"), "high_risk": state.get("high_risk")},
        "events": state.get("events", 0),
        "spawns": {"total": sum(spawns.values()), "by_worker": spawns,
                   "list": attempts_, "seconds": seconds_by_worker(attempts_),
                   "continued": continued_counts(attempts_)},
        "tokens": token_totals(attempts_),
        "gates": {"total": len(gates_),
                  "seconds": sum(g["seconds"] for g in gates_ if g["seconds"] is not None),
                  "list": gates_},
        "time": run_time(state, written, attempts_, gates_),
        "rounds": {"total": budget.get("total"), "spent": len(spends),
                   "remaining": budget.get("remaining"),
                   "raised": sum(int(r.get("by", 0) or 0)
                                 for r in budget.get("raises") or []),
                   "spends": [{"id": s.get("id"), "what": s.get("what")} for s in spends]},
        "stops": {"total": len(stops),
                  "by_number": tally(stops, lambda s: "none" if s.get("number") is None
                                     else str(s["number"])),
                  "list": [{"number": s.get("number"), "rule": s.get("rule"),
                            "phase": s.get("phase")} for s in stops]},
        "refused": {"total": len(refusals),
                    "by_worker": tally(refusals, lambda r: r.get("worker")),
                    "by_token": tally(refusals, lambda r: r.get("token"))},
        "code_review": code_review(state, ad),
        "security_review": security_review(ad),
        # The numbers that decide three later folds (see the module docstring).
        "panel": guarded(panel, ad),
        "ci_triage": guarded(ci_triage, state, attempts_),
        "lookups": guarded(lookups, state, ad, attempts_),
        "diff": diff(state),
        # An experiment (lib/held_back.py): None on a run that holds no check back.
        "held_back": held_back.numbers(state),
    }


def attempts(state, lines=()):
    """One entry per time a brief was sent out, in the order sent (see the
    module docstring)."""
    briefs_ = state.get("briefs") or []
    by_job = {(b["worker"], b["n"]): b for b in briefs_}
    last_attempt, out = {}, []
    for b in briefs_:
        sends = [b.get("at")] + list(b.get("resends") or [])
        # Sent out again with no times kept (a run from before format 2).
        sends += [None] * max(0, int(b.get("resent", 0) or 0) - len(b.get("resends") or []))
        attempt = last_attempt.get((b["worker"], b.get("retry")), 0) \
            if b.get("retry") is not None else 0
        replaced = by_job.get((b["worker"], b.get("retried_as")))
        ended = b.get("ended") or {}
        ends = []
        for i in range(len(sends)):
            if i + 1 < len(sends):
                ends.append((sends[i + 1], "no result"))
            elif ended:
                ends.append((ended.get("at"), ended.get("outcome")))
            elif replaced is not None:
                ends.append((replaced.get("at"), "no result"))
            else:
                ends.append((None, "open"))
        stopped = [epoch(s) for s in b.get("stopped") or []]
        for i, start in enumerate(sends):
            # A stop ended the attempt (it was not waited for after it): its
            # seconds stop there, not at the user's answer.
            a, e = epoch(start), epoch(ends[i][0])
            at = [s for s in stopped if s is not None and a is not None and s >= a
                  and (e is None or s < e)]
            if at:
                ends[i] = (iso(min(at)), "stopped")
        owned = spawn_lines(lines, f"{b['worker']}-{b['n']}", sends, ends[-1][0])
        for i, start in enumerate(sends):
            attempt += 1
            end, outcome = ends[i]
            # Only a brief's first send is offered to an earlier worker: one sent
            # out again goes to a fresh spawn (cmd_next pending_briefs).
            offered = b.get("continues") if i == 0 else None
            out.append({"worker": b["worker"], "mode": b.get("mode"), "brief": b["n"],
                        "attempt": attempt, "started": start,
                        "seconds": seconds_between(start, end), "outcome": outcome,
                        "tokens": summed(owned[i]), "continues": offered,
                        "continued": continued(lines, offered, owned[i])})
        last_attempt[(b["worker"], b["n"])] = attempt
    return out


def continued(lines, offered, owned):
    """Whether an attempt offered to the worker that did job `offered` went to
    it: its tokens line names the same agent as a line of that job. None when
    it wasn't offered, or no line with an agent id on each side tells."""
    def ids(found):
        return {(x.get("session"), x["agent"]) for x in found
                if isinstance(x.get("agent"), str) and x["agent"]}

    if not offered:
        return None
    earlier, mine = ids(x for x in lines if x["job"] == offered), ids(owned)
    if not earlier or not mine:
        return None
    return bool(earlier & mine)


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def seconds_between(start, end):
    a, b = epoch(start), epoch(end)
    return None if a is None or b is None else max(0, round(b - a))


def continued_counts(attempts_):
    """How many spawns `next` offered to an earlier worker (a CONTINUE line),
    how many the hook saw go to it, and how many to a fresh spawn instead."""
    return {"offered": sum(1 for a in attempts_ if a["continues"]),
            "continued": sum(1 for a in attempts_ if a["continued"]),
            "fresh": sum(1 for a in attempts_ if a["continued"] is False)}


def seconds_by_worker(attempts_):
    by = {}
    for a in attempts_:
        if a["seconds"] is not None:
            by[a["worker"]] = by.get(a["worker"], 0) + a["seconds"]
    return {"total": sum(by.values()), "by_worker": by}


def token_lines(state):
    """The run's lines of its tokens file, each with `added`: the counts it
    adds to the highest the same agent's earlier lines had (a continued
    agent's transcript holds both jobs). [] when there is no file or it can't be read;
    a line that isn't one the hook writes is skipped."""
    try:
        text = tokens_path(state).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    key, lines = run_key(state.get("artifact_dir")), []
    for raw in text.splitlines():
        try:
            line = json.loads(raw)
            if line.get("run") != key or not isinstance(line.get("job"), str):
                continue
            line["t"] = float(line["at"])
            line["usage"] = {k: int(line["usage"][k]) for k in TOKEN_KEYS}
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        lines.append(line)
    lines.sort(key=lambda x: x["t"])
    seen = {}
    for line in lines:
        agent = (line.get("session"), line.get("agent"))
        before = seen.get(agent, dict.fromkeys(TOKEN_KEYS, 0))
        line["added"] = {k: max(0, line["usage"][k] - before[k]) for k in TOKEN_KEYS}
        # The highest count so far: a line that missed a nested agent (its
        # meta file read mid-write) must not make the next line count it twice.
        seen[agent] = {k: max(before[k], line["usage"][k]) for k in TOKEN_KEYS}
    return lines


def spawn_lines(lines, job_, sends, last_end):
    """The lines of job `job_`, by send: a line belongs to the latest send
    stamped no later than it (a worker stops before its result is recorded),
    and none after the last send's end (its second included) or before the
    first send. A send with no time owns none."""
    starts = [epoch(s) for s in sends]
    stop = epoch(last_end)
    owned = [[] for _ in sends]
    for line in lines:
        if line["job"] != job_ or (stop is not None and line["t"] >= stop + 1):
            continue
        at = [i for i, a in enumerate(starts) if a is not None and a <= line["t"]]
        if at:
            owned[at[-1]].append(line)
    return owned


def summed(lines):
    """The lines' added counts, with their total; None for no line."""
    if not lines:
        return None
    total = {k: sum(x["added"][k] for x in lines) for k in TOKEN_KEYS}
    total["total"] = sum(total.values())
    return total


def token_totals(attempts_):
    measured = [a for a in attempts_ if a["tokens"] is not None]
    by = {}
    for a in measured:
        into = by.setdefault(a["worker"], dict.fromkeys(TOKEN_KEYS + ("total",), 0))
        for k in into:
            into[k] += a["tokens"][k]
    total = None
    if measured:
        total = {k: sum(w[k] for w in by.values()) for k in TOKEN_KEYS + ("total",)}
    return {"measured": len(measured), "unmeasured": len(attempts_) - len(measured),
            "total": total, "by_worker": by or None}


def gate_waits(state):
    """Each answered gate, with the seconds from `next` asking it to the answer."""
    return [{"gate": g.get("gate"), "choice": g.get("choice"),
             "seconds": seconds_between(g.get("asked"), g.get("at"))}
            for g in state.get("gates") or []]


def run_time(state, written, attempts_, gates_):
    total = seconds_between(state.get("created"), written)
    waits = sum(g["seconds"] for g in gates_ if g["seconds"] is not None)
    return {"run_seconds": total,
            "worker_seconds": seconds_by_worker(attempts_)["total"],
            "gate_seconds": waits,
            "run_seconds_without_gates": None if total is None else max(0, total - waits)}


def code_review(state, ad):
    """CODE_REVIEW.md's findings, kept (must-fix, advisory) and dropped (noise,
    pre-existing); None with no review, or one that can't be read."""
    path = ad / "CODE_REVIEW.md"
    if not path.is_file():
        return None
    try:
        text = art.read(path)
        earlier = judgment.earlier_report(text) or {}
        pending = judgment.table_rows(text, "Pending re-vote")[1]
    except (art.ArtifactError, judgment.JudgmentError):
        return None
    must, advisory = len(earlier.get("must_fix") or []), len(earlier.get("advisory") or [])
    noise, dropped = len(earlier.get("noise") or []), int(earlier.get("dropped") or 0)
    return {"passes": len((state.get("phase6") or {}).get("passes") or []),
            "must_fix": must, "advisory": advisory, "pending": len(pending),
            "noise": noise, "pre_existing": dropped,
            "kept": must + advisory, "dropped": noise + dropped}


def security_review(ad):
    """SECURITY_REVIEW.md's findings: kept (not refuted) and dropped (refuted);
    None with no review, or one that can't be read."""
    path = ad / "SECURITY_REVIEW.md"
    if not path.is_file():
        return None
    try:
        text = art.read(path)
        _, rows = art.first_table(art.find_section(text, "Findings") or "",
                                  ("ID", "Verdict", "Status"), "SECURITY_REVIEW.md")
    except art.ArtifactError:
        return None
    rows = [r for r in rows if r.get("ID", "").strip()]
    refuted = sum(1 for r in rows if r.get("Verified", "").strip().lower() == "refuted")
    return {"findings": len(rows), "refuted": refuted, "kept": len(rows) - refuted,
            "dropped": refuted}


def guarded(block, *args):
    """`block`'s numbers, or None when it fails on a state or a file it can't
    read: one block that can't be counted never costs the others."""
    try:
        return block(*args)
    except Exception:  # metrics never stop the run
        return None


SLOT = re.compile(r"R\d")  # a panel slot's name, as findings.md's `Raised by` gives it
PANEL_COUNTS = ("raised", "kept", "must_fix", "advisory", "alone", "alone_kept")


def panel(ad):
    """The review panel's findings per slot, and its re-votes; None with no
    panel pass (see the module docstring)."""
    review = ad / "review"
    passes = []
    for folder in sorted(review.iterdir()) if review.is_dir() else ():
        match = re.fullmatch(r"pass-(\d+)", folder.name)
        if match and (folder / "findings.md").is_file():
            passes.append((int(match.group(1)), folder))
    if not passes:
        return None
    slots = {f"R{k}": dict.fromkeys(PANEL_COUNTS, 0) for k in range(1, judgment.PANEL + 1)}
    revotes = {"findings": 0, "decided": 0, "changed": 0}
    try:
        final = judgment.earlier_report(art.read(ad / "CODE_REVIEW.md")) or {}
    except art.ArtifactError:
        final = {}
    ids = {key: {r["ID"].strip() for r in final.get(key) or []}
           for key in ("must_fix", "advisory")}
    counted, unread, listed = 0, 0, []
    short = {"passes": 0, "alone": 0, "alone_kept": 0}
    for n, folder in sorted(passes):
        try:
            findings_md = art.read(folder / "findings.md")
            before = folder / "CODE_REVIEW.before.md"
            earlier = art.read(before) if before.is_file() else None
            if earlier is None and n > 1:
                raise art.ArtifactError("no snapshot of the report before the pass")
            _, result = judgment.build(branch="", pass_n=n, scope="", tree="",
                                       findings_md=findings_md,
                                       judgment_md=art.read(folder / "JUDGMENT.md"),
                                       earlier_md=earlier or "")
        except (art.ArtifactError, judgment.JudgmentError):
            unread += 1  # the judge has not judged it yet, or its files changed
            continue
        counted += 1
        found, finished = judgment.parse_findings(findings_md)[:2]
        listed.append({"pass": n, "finished": len(finished)})
        # A lone finding means one reader in three saw it only when all three read.
        full = len(finished) == judgment.PANEL
        short["passes"] += not full
        for item in found.values():
            if SLOT.fullmatch(item["raised_by"]):
                slots.setdefault(item["raised_by"],
                                 dict.fromkeys(PANEL_COUNTS, 0))["raised"] += 1
        for item in result["judged"]:
            outcome = item["outcome"]
            if outcome == "pending":
                revotes["findings"] += 1
                outcome = ("must_fix" if item["id"] in ids["must_fix"] else
                           "advisory" if item["id"] in ids["advisory"] else "pending")
                revotes["decided"] += outcome != "pending"
                revotes["changed"] += outcome == "must_fix"
            if outcome == "pre-existing":
                continue
            kept = outcome in ("must_fix", "advisory", "pending")
            raisers = [r for r in item["raisers"] if SLOT.fullmatch(r)]
            alone = len(raisers) == 1
            if alone and not full:
                short["alone"] += 1
                short["alone_kept"] += kept
            for slot in raisers:
                into = slots.setdefault(slot, dict.fromkeys(PANEL_COUNTS, 0))
                into["alone"] += alone and full
                into["alone_kept"] += alone and full and kept
                into["kept"] += kept
                if outcome in ("must_fix", "advisory"):
                    into[outcome] += 1
    return {"passes": counted, "unread": unread, "list": listed, "slots": slots,
            "alone_kept": sum(s["alone_kept"] for s in slots.values()),
            "short": short, "revotes": revotes}


def chains(state, worker, mode=None):
    """Each job of `worker` (in `mode`) briefed fresh, followed by the briefs
    that re-spawned it after a refusal: [[brief, retry, ...]]."""
    briefs_ = [b for b in state.get("briefs") or [] if b["worker"] == worker
               and (mode is None or b.get("mode") == mode)]
    by_n = {b["n"]: b for b in briefs_}
    out = []
    for b in briefs_:
        if b.get("retry") in by_n:
            continue  # counted in the chain of the job it re-spawns
        chain, seen = [b], {b["n"]}
        while chain[-1].get("retried_as") in by_n and chain[-1]["retried_as"] not in seen:
            chain.append(by_n[chain[-1]["retried_as"]])
            seen.add(chain[-1]["n"])
        out.append(chain)
    return out


def job_cost(attempts_, worker, ns):
    """(attempts, seconds, tokens) of `worker`'s attempts on briefs `ns`:
    seconds and tokens each a sum, or None when there is no attempt or one of
    them was not measured (never a partial sum)."""
    mine = [a for a in attempts_ if a["worker"] == worker and a["brief"] in ns]
    if not mine:
        return 0, None, None
    seconds = None if any(a["seconds"] is None for a in mine) else \
        sum(a["seconds"] for a in mine)
    tokens = None if any(a["tokens"] is None for a in mine) else \
        sum(a["tokens"]["total"] for a in mine)
    return len(mine), seconds, tokens


def results(state, worker):
    """{brief n: the `next` of its accepted ok return} for `worker`."""
    return {e["n"]: e.get("next") for e in state.get("log") or []
            if e["worker"] == worker and e.get("status") == "ok"}


TRIAGE_CLASSES = ("CODE", "INFRA", "FLAKY", "SECRET", "UNKNOWN")


def ci_triage(state, attempts_):
    """Each CI triage: its class, its cost, and for CODE its correction's coder."""
    said = results(state, "triager")
    items = []
    for chain in chains(state, "triager", "ci"):
        ns = [b["n"] for b in chain]
        answered = [n for n in ns if said.get(n) in TRIAGE_CLASSES]
        cls = said[answered[-1]] if answered else None
        _, seconds, tokens = job_cost(attempts_, "triager", ns)
        items.append({"class": cls, "seconds": seconds, "tokens": tokens,
                      "correction": (triage_correction(state, attempts_, answered[-1])
                                     if cls == "CODE" else None)})
    by_class = dict.fromkeys(TRIAGE_CLASSES + ("none",), 0)
    for item in items:
        by_class[item["class"] or "none"] += 1
    return {"total": len(items), "by_class": by_class, "list": items}


def triage_correction(state, attempts_, n):
    """The coder spawns of every correction CI triage <n> led to (its own, or
    a review pass's correction that took it on), a set-aside one included (it
    changed nothing and the user went on: its coder still ran): {spawns,
    seconds, tokens, with_review}, or None when none was started for it. A
    coder counts when briefed from a correction's start until the next
    correction or pass."""
    p6 = state.get("phase6") or {}
    corrections = p6.get("corrections") or []
    spend = f"ci-{n}"
    ns, with_review, found = [], False, False
    for i, corr in enumerate(corrections):
        if corr.get("spend_id") != spend and spend not in (corr.get("also") or []):
            continue
        found = True
        with_review = with_review or corr.get("spend_id") != spend
        start = corr.get("seq", 0)
        later = [k.get("seq", 0) for k in corrections[i + 1:]] + \
            [p.get("seq", 0) for p in p6.get("passes") or [] if p.get("seq", 0) > start]
        end = min(later, default=None)
        ns += [b["n"] for b in state.get("briefs") or [] if b["worker"] == "coder"
               and b.get("seq", 0) >= start and (end is None or b.get("seq", 0) < end)
               and b["n"] not in ns]
    if not found:
        return None
    spawns, seconds, tokens = job_cost(attempts_, "coder", ns)
    return {"spawns": spawns, "seconds": seconds, "tokens": tokens,
            "with_review": with_review}


LOOKUP_RESULTS = ("ANSWERED", "OUT_OF_SCOPE")


def lookups(state, ad, attempts_):
    """Each lookup, by who asked it: the saved-profile check setup made, and
    the orchestrator's own in the run."""
    items = []
    try:
        origin = json.loads((ad / "profile-origin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        origin = None
    saved = origin.get("lookups") if isinstance(origin, dict) else None
    for job_ in saved if isinstance(saved, list) else []:
        if not isinstance(job_, dict):
            continue
        seconds = job_.get("seconds")
        items.append({"asked_by": "saved_profile",
                      "result": job_["result"] if job_.get("result") in LOOKUP_RESULTS
                      else None,
                      "seconds": seconds if type(seconds) is int else None,
                      "tokens": None})
    said = results(state, "lookup")
    for chain in chains(state, "lookup"):
        ns = [b["n"] for b in chain]
        answered = [n for n in ns if said.get(n) in LOOKUP_RESULTS]
        _, seconds, tokens = job_cost(attempts_, "lookup", ns)
        items.append({"asked_by": "orchestrator",
                      "result": said[answered[-1]] if answered else None,
                      "seconds": seconds, "tokens": tokens})
    by_asker = {"saved_profile": 0, "orchestrator": 0}
    by_result = dict.fromkeys(LOOKUP_RESULTS + ("none",), 0)
    for item in items:
        by_asker[item["asked_by"]] += 1
        by_result[item["result"] or "none"] += 1
    return {"total": len(items), "by_asker": by_asker, "by_result": by_result,
            "list": items}


def diff(state):
    """The build's diff size from the post-build risk re-check, or None before it."""
    check = state.get("risk_recheck")
    if not check:
        return None
    return {"files": check.get("files"), "lines": check.get("lines"),
            "high": bool(check.get("high"))}


def write(artifact_dir):
    """Write metrics.json into the run's artifact dir, and the same text to
    saved_path(). Raises nothing: returns one line for each file it could not
    write (an empty list once both are written)."""
    try:
        state = st.load(artifact_dir)
    except st.StateError as exc:
        return [f"metrics.json not written: {exc}"]
    try:
        text = json.dumps(build(state, Path(state["artifact_dir"])), indent=2,
                          sort_keys=True) + "\n"
    except Exception as exc:  # a state it can't read must never fail `next`
        return [f"metrics.json not written: {type(exc).__name__}: {exc}"]
    errors = []
    try:
        st._atomic_write(Path(artifact_dir) / FILE, text)
    except OSError as exc:
        errors.append(f"metrics.json not written: {exc}")
    copy = saved_path(state)
    try:
        copy.parent.mkdir(parents=True, exist_ok=True)
        st._atomic_write(copy, text)
    except OSError as exc:
        errors.append(f"{COPY_NOT_WRITTEN} to {copy}: {exc}")
    return errors


def copy_error(state):
    """Whether the copy can be written now, tried the way write() writes it,
    for a text no write comes before (the worktree question): the folder made,
    then a temporary file created in it and removed. None when both worked,
    else the error's text. Leaves no file behind and raises nothing."""
    folder = saved_path(state).parent
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder):
            pass
    except OSError as exc:
        return str(exc)
    return None


def note_stop(state, tally_, rule, phase):
    """Count the stop `next` is printing, once: `tally_` is the {number, count}
    the stop carried. A stop that isn't counted (a hold), or the one counted
    last and not cleared since (reported again), changes nothing. Whether state
    changed."""
    if not tally_.get("count", True) or state.get("stop_shown") == rule:
        return False
    state.setdefault("stops", []).append({
        "number": tally_.get("number"), "rule": rule, "phase": phase,
        "at": st.now(), "seq": st.seq(state)})
    state["stop_shown"] = rule
    return True


def clear_stop(state):
    """Something other than a stop ran: the next stop counts again. Whether
    state changed."""
    return state.pop("stop_shown", None) is not None
