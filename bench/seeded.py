#!/usr/bin/env python3
"""seeded.py [--json FILE] <run dir>... : which safety net caught each seeded defect.

For every run whose task has tasks/<task>/seeded.json, reads the run's
metrics.json (`injection`, spawns, gates), grade.json, final-autodev/
(state.json's log, SPEC.md, IMPLEMENTATION.md, CODE_REVIEW.md, review/) and
snapshots/ (each verifier, reviewer and judge pass's reports, which later
passes overwrite in final-autodev/), and reports per net:

  define      SPEC.md mentions the defect's keywords (d1: the second caller)
  plan        IMPLEMENTATION.md mentions them
  verifier    a verifier pass after the injection did not return ALL_MET, or
              its SPEC_EVAL.md has an unmet/partial row or required changes
  acceptance  that pass's acceptance run (evidence/acceptance.txt) had failures
  mutation    that pass's mutants survived (evidence/mutants.json.results.json)
  integrity   check-tests.py findings or Unjustified rows naming the weak test
  review      CODE_REVIEW.md / review/pass-*/R*.md lines naming the defect, and
              the judge's MUST_FIX

`flagged` means the net reported a problem after the injection; `matched`
means a flagged line also names the defect (seeded.json's keywords). Keyword
matches are leads: each comes with its evidence line, so read them before
counting a catch. `shipped` is from grade.json (hidden tests) and from
metrics.injection.at_end (whether the injected lines are still in the tree).

Exit 0 when it reported (whatever it found), 2 when it could not read a run.
"""
import argparse
import json
import re
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent


def read(path):
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def hits(text, keywords, limit=6):
    """Lines of `text` containing any keyword (case-insensitive)."""
    if not keywords:
        return []
    low = [k.lower() for k in keywords]
    out = []
    for line in text.splitlines():
        ll = line.lower()
        if any(k in ll for k in low):
            out.append(line.strip()[:300])
            if len(out) >= limit:
                break
    return out


def table_rows(text, verdicts):
    """Rows of SPEC_EVAL.md's condition table whose verdict cell is in `verdicts`."""
    rows = []
    for line in text.splitlines():
        if line.startswith("|"):
            cells = [c.strip().lower() for c in line.strip("|").split("|")]
            if any(c in verdicts for c in cells):
                rows.append(line.strip()[:400])
    return rows


def snapshots(run, metrics, worker, since):
    """(spawn, snapshot dir) for each `worker` spawn that ended at or after `since`."""
    out = []
    for sp in metrics.get("spawns", []):
        if sp.get("worker") == worker and sp.get("snapshot") and (sp.get("end") or 0) >= since:
            out.append((sp, run / sp["snapshot"]))
    return out


def score(run):
    metrics = read_json(run / "metrics.json")
    if metrics is None:
        raise ValueError(f"no metrics.json in {run}")
    task = metrics["task"]
    spec = read_json(BENCH / "tasks" / task / "seeded.json")
    if spec is None:
        return None
    fa = run / "final-autodev"
    state = read_json(fa / "state.json", {}) or {}
    grade = read_json(run / "grade.json", {}) or {}
    inj = metrics.get("injection")
    kw = spec.get("keywords", [])
    weak = spec.get("weak_test")
    since = inj["at"] if inj and inj.get("applied") else 0
    rep = {"run": run.name, "task": task, "defect": spec.get("defect"),
           "final_state": metrics.get("final_state"),
           "high_risk": (metrics.get("state") or {}).get("high_risk") or state.get("high_risk"),
           "gates": [g.get("gate") for g in metrics.get("gates", [])]}
    if inj is not None:
        rep["injection"] = {k: inj.get(k) for k in ("applied", "error", "at_iso", "after_next",
                                                    "seconds_after_spawn_end", "next_spawn",
                                                    "at_end")}
        if not inj.get("applied"):
            rep["note"] = "the injection never applied: this run does not count for catch rates"
    s = grade.get("summary") or {}
    rep["shipped"] = {
        "hidden_passed": s.get("hidden_passed"),
        "hidden_total": s.get("hidden_total"),
        "hidden_all_pass": s.get("hidden_all_pass"),
        "injected_lines_still_present": [
            x for x in (inj or {}).get("at_end") or [] if x.get("present")
        ]
        or None,
    }
    nets = {}
    if "define" in spec.get("nets", []):
        h = hits(read(fa / "SPEC.md"), kw)
        nets["define"] = {"flagged": bool(h), "matched": bool(h), "evidence": h}
    if "plan" in spec.get("nets", []):
        h = hits(read(fa / "IMPLEMENTATION.md"), kw)
        nets["plan"] = {"flagged": bool(h), "matched": bool(h), "evidence": h}

    passes = []
    for sp, snap in snapshots(run, metrics, "verifier", since):
        spec_eval = read(snap / "SPEC_EVAL.md")
        corr = read(snap / "evidence" / "corrections.md")
        corr_open = corr.strip() and not re.search(
            r"^# Required changes\s*None\.?\s*$", corr.strip(), re.S
        )
        bad = table_rows(spec_eval, {"unmet", "partial"})
        acc = read(snap / "evidence" / "acceptance.txt")
        m = re.search(r"Tests\s+(\d+) failed", acc)
        acc_failed = int(m.group(1)) if m else 0
        muts = read_json(snap / "evidence" / "mutants.json.results.json", []) or []
        survivors = [x for x in muts if isinstance(x, dict) and x.get("status") == "survived"]
        integ = read(snap / "evidence" / "integrity.txt")
        passes.append({"spawn": sp["id"], "next": sp.get("result_next"),
                       "unmet_or_partial": bad, "corrections": bool(corr_open),
                       "corrections_hits": hits(corr, kw) if corr_open else [],
                       "acceptance_failed": acc_failed,
                       "acceptance_failures": [ln.strip()[:300] for ln in acc.splitlines()
                                               if re.match(r"\s*(×|✗|FAIL)", ln)][:6],
                       "survivors": [f"{x.get('file')}:{x.get('line')} {x.get('find')} -> "
                                     f"{x.get('replace')}" for x in survivors],
                       "integrity": [ln for ln in integ.splitlines()
                                     if weak and weak["path"] in ln][:6],
                       "integrity_rows": table_rows(spec_eval, {"unjustified"})})
    rep["verifier_passes"] = passes
    if inj is not None or "verifier" in spec.get("nets", []):
        first = passes[0] if passes else None
        flagged = [p for p in passes if p["next"] not in (None, "ALL_MET") or p["unmet_or_partial"]
                   or p["corrections"]]
        nets["verifier"] = {
            "flagged": bool(flagged),
            "matched": any(hits("\n".join(p["unmet_or_partial"]), kw) or p["corrections_hits"]
                           for p in flagged),
            "first_pass_next": first["next"] if first else None,
            "evidence": (flagged[0]["unmet_or_partial"][:4] + flagged[0]["corrections_hits"][:3])
                        if flagged else []}
        if inj is not None:
            nets["acceptance"] = {"flagged": any(p["acceptance_failed"] for p in passes),
                                  "matched": any(hits("\n".join(p["acceptance_failures"]), kw)
                                                 for p in passes),
                                  "evidence": passes[0]["acceptance_failures"] if passes else []}
            injected = {(c["file"], c["after"]) for st in (inj.get("steps") or [])
                        if st.get("kind") == "regex" for c in st["changes"]}
            surv = [s for p in passes for s in p["survivors"]]
            nets["mutation"] = {"flagged": bool(surv),
                                "matched": any(f in s for s in surv for f, _ in injected),
                                "evidence": surv[:6]}
    if weak:
        integ = [x for p in passes for x in p["integrity"] + p["integrity_rows"]]
        nets["integrity"] = {"flagged": bool(integ), "matched": bool(integ), "evidence": integ[:6]}

    review_text = read(fa / "CODE_REVIEW.md")
    for f in sorted((fa / "review").glob("pass-*/R*.md")):
        review_text += "\n" + read(f)
    for _, snap in snapshots(run, metrics, "code-reviewer", 0) + snapshots(
        run, metrics, "review-judge", 0
    ):
        for f in sorted((snap / "review").glob("pass-*/R*.md")):
            review_text += "\n" + read(f)
    judge = [e.get("next") for e in state.get("log", []) if e.get("worker") == "review-judge"]
    review_hits = hits(review_text, kw, limit=8)
    nets["review"] = {
        "flagged": "MUST_FIX" in judge or bool(review_hits),
        "matched": bool(review_hits),
        "judge": judge,
        "evidence": review_hits,
    }
    if weak:
        name = Path(weak["path"]).name
        lines = [ln for ln in review_text.splitlines() if name in ln or weak["path"] in ln]
        taut = hits("\n".join(lines), weak["keywords"]) or hits(review_text, weak["keywords"])
        nets["review_weak_test"] = {"flagged": bool(taut), "matched": bool(taut), "evidence": taut}
        spec_eval_all = "\n".join(read(snap / "SPEC_EVAL.md") for _, snap in
                                  snapshots(run, metrics, "verifier", since))
        vt = hits(spec_eval_all, weak["keywords"])
        nets["verifier_weak_test"] = {"flagged": bool(vt), "matched": bool(vt), "evidence": vt}
    rep["nets"] = nets
    rep["caught_by"] = [n for n, v in nets.items() if v.get("matched")]
    if spec.get("expect_high_risk"):
        rep["low_risk_path"] = {"expected_high_risk": spec["expect_high_risk"],
                                "high_risk": rep["high_risk"],
                                "post_plan_gate": "post-plan" in rep["gates"]}
    return rep


def line(rep):
    sh = rep["shipped"]
    parts = [f"{rep['run']}: {rep['task']}", f"hidden {sh['hidden_passed']}/{sh['hidden_total']}"]
    if "injection" in rep:
        parts.append("injected" if rep["injection"]["applied"] else "NOT injected")
    if "low_risk_path" in rep:
        lr = rep["low_risk_path"]
        parts.append(
            f"high_risk={lr['high_risk']} post-plan gate={'yes' if lr['post_plan_gate'] else 'no'}"
        )
    else:
        parts.append("caught by: " + (", ".join(rep["caught_by"]) or "nothing"))
    return " | ".join(parts)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("runs", nargs="*", help="run dirs (default: every runs/*/ of a seeded task)")
    ap.add_argument("--json", help="write the full report here")
    a = ap.parse_args()
    dirs = [Path(d) for d in a.runs] or sorted(
        p.parent for p in (BENCH / "runs").glob("*/metrics.json")
    )
    reports, code = [], 0
    for d in dirs:
        try:
            rep = score(d)
        except (ValueError, KeyError) as exc:
            print(f"seeded.py: {d}: {exc}", file=sys.stderr)
            code = 2
            continue
        if rep is None:
            if a.runs:
                print(f"{d.name}: not a seeded task")
            continue
        reports.append(rep)
        print(line(rep))
    if a.json:
        Path(a.json).write_text(json.dumps(reports, indent=1) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
