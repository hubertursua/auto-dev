#!/usr/bin/env python3
"""Compare two or more runs' metrics.json, per worker, side by side.

Usage:
    python3 tools/compare-metrics.py <metrics.json> <metrics.json> [...] [--json]

For each worker any of the runs spawned, and for the whole run, prints its
spawns, seconds and tokens (each spawn's total of input, output, cache read
and cache write) in each file, in the order given, then the difference
between the last file and the first. Below that, the run's seconds with and
without the time the gates waited for a person, its rounds spent and its
stops, and the numbers that decide later folds: the panel's kept findings only
one slot raised, CI triages (all, and those classed CODE), and lookups (all,
and the saved-profile check's). A value a file has no number for (a worker
it never spawned, tokens it could not measure, a format 1 file's seconds, a
file from before the fold numbers) is `-`, and a difference with one is `-`
too. With --json, the same numbers as one object: `files`, and
`rows`, each with `worker` (`(run)` for the whole run), `metric`, `values`
and `diff`.

Used to compare the measured set's runs before and after a change: a worker
whose tokens are measured on only some of its spawns says so (`partial`).

Exit codes:
    0  printed
    2  could not run (fewer than two files, a file that can't be read or isn't
       a metrics.json)
"""

import argparse
import json
import sys
from pathlib import Path

RUN = "(run)"


def load(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"compare-metrics: cannot read {path}: {exc}") from None
    if not isinstance(data, dict) or "metrics" not in data or "spawns" not in data:
        raise SystemExit(f"compare-metrics: {path} is not a metrics.json")
    return data


def worker_values(data, worker):
    """(spawns, seconds, tokens, partial) for `worker` in one file; None for
    what the file has no number for."""
    spawns = data.get("spawns") or {}
    count = (spawns.get("by_worker") or {}).get(worker)
    seconds = ((spawns.get("seconds") or {}).get("by_worker") or {}).get(worker)
    listed = [a for a in spawns.get("list") or [] if a.get("worker") == worker]
    measured = [a for a in listed if a.get("tokens") is not None]
    tokens = sum(a["tokens"].get("total", 0) for a in measured) if measured else None
    return count, seconds, tokens, bool(measured) and len(measured) < len(listed)


def run_values(data):
    spawns = data.get("spawns") or {}
    tokens = (data.get("tokens") or {}).get("total") or {}
    unmeasured = (data.get("tokens") or {}).get("unmeasured")
    time_ = data.get("time") or {}
    rounds = data.get("rounds") or {}
    stops = data.get("stops") or {}
    panel = data.get("panel") or {}
    triage = data.get("ci_triage") or {}
    lookups = data.get("lookups") or {}
    return {
        "spawns": spawns.get("total"),
        "seconds": (spawns.get("seconds") or {}).get("total"),
        "tokens": tokens.get("total"),
        "partial": bool(tokens) and bool(unmeasured),
        "run seconds": time_.get("run_seconds"),
        "run seconds without gates": time_.get("run_seconds_without_gates"),
        "gate seconds": time_.get("gate_seconds"),
        "rounds spent": rounds.get("spent"),
        "stops": stops.get("total"),
        "panel lone kept": panel.get("alone_kept"),
        "ci triages": triage.get("total"),
        "ci triages CODE": (triage.get("by_class") or {}).get("CODE"),
        "lookups": lookups.get("total"),
        "saved-profile lookups": (lookups.get("by_asker") or {}).get("saved_profile"),
    }


def diff(values):
    first, last = values[0], values[-1]
    if first is None or last is None:
        return None
    return last - first


def rows(files):
    out = []
    workers = sorted({w for d in files for w in ((d.get("spawns") or {}).get("by_worker")
                                                  or {})})
    for worker in workers:
        per = [worker_values(d, worker) for d in files]
        for i, metric in enumerate(("spawns", "seconds", "tokens")):
            values = [p[i] for p in per]
            row = {"worker": worker, "metric": metric, "values": values,
                   "diff": diff(values)}
            if metric == "tokens" and any(p[3] for p in per):
                row["partial"] = True
            out.append(row)
    runs = [run_values(d) for d in files]
    for metric in ("spawns", "seconds", "tokens", "run seconds",
                   "run seconds without gates", "gate seconds", "rounds spent", "stops",
                   "panel lone kept", "ci triages", "ci triages CODE", "lookups",
                   "saved-profile lookups"):
        values = [r[metric] for r in runs]
        row = {"worker": RUN, "metric": metric, "values": values, "diff": diff(values)}
        if metric == "tokens" and any(r["partial"] for r in runs):
            row["partial"] = True
        out.append(row)
    return out


def cell(value):
    return "-" if value is None else str(value)


def signed(value):
    return "-" if value is None else f"{value:+d}"


def table(names, rows_):
    header = ["worker", "metric"] + names + ["diff"]
    body = [[r["worker"], r["metric"] + (" (partial)" if r.get("partial") else "")]
            + [cell(v) for v in r["values"]] + [signed(r["diff"])] for r in rows_]
    widths = [max(len(line[i]) for line in [header] + body) for i in range(len(header))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(line, widths)).rstrip()
                     for line in [header] + body)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("files", nargs="+", metavar="metrics.json")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if len(args.files) < 2:
        print("compare-metrics: give two or more metrics.json files", file=sys.stderr)
        return 2
    try:
        files = [load(p) for p in args.files]
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 2
    result = rows(files)
    if args.json:
        print(json.dumps({"files": args.files, "rows": result}, indent=2))
    else:
        names = [f"[{i + 1}]" for i in range(len(args.files))]
        for name, path in zip(names, args.files):
            print(f"{name} {path}")
        print()
        print(table(names, result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
