#!/usr/bin/env python3
"""Check that a real-repo task's hidden tests are fair: they fail on the base and pass
with the upstream fix.

verify_real.py --task <task> [--keep] [--workdir DIR]

Fetches repo.json's `commit` and `fix_commit` from `url`, each at depth 1, into one
fresh temporary repo (a diff of two fetched commits needs only their trees), checks
that package.json at `commit` names repo.json's `package` and that every
`hidden_files` path exists at `fix_commit`, then grades twice with grade.py:

  base       `commit` as it is: exactly the `fail_to_pass` tests must fail (a
             `hidden_checks` entry may fail too)
  reference  `commit` plus `git diff <commit> <fix_commit>` applied: every
             fail_to_pass test and every hidden check must pass

and prints one JSON summary. The temporary repo is removed unless --keep. Nothing is
pushed, and nothing is written into this repo.

Exit 0 when the task holds, 1 when it doesn't, 2 when it could not run.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BENCH = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH))
from grade import Fail, fetch_commits  # noqa: E402


def holds(base_failed, ref_failed, f2p, checks, ref_f2p_passed):
    """The task is fair: on the base exactly the fail-to-pass tests fail (a hidden check
    may fail too), and with the fix every fail-to-pass test and every check passes."""
    return (base_failed - checks == f2p and not (ref_failed & (f2p | checks))
            and ref_f2p_passed == len(f2p))


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, check=False, **kw)


def grade(task, checkout, out):
    p = sh([sys.executable, str(BENCH / "grade.py"), "--task", task, "--checkout", str(checkout),
            "--out", str(out)])
    try:
        verdict = json.loads(out.read_text())
    except (OSError, ValueError):
        raise Fail(f"grade.py wrote no verdict (exit {p.returncode}): {p.stderr[-500:]}") from None
    if p.returncode:
        raise Fail(f"grade.py could not run: {verdict.get('error')}")
    return verdict


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", required=True)
    ap.add_argument("--keep", action="store_true", help="keep the temporary repo and grades")
    ap.add_argument("--workdir", help="where the temporary repo goes (default: the system's)")
    a = ap.parse_args()
    meta_file = BENCH / "tasks" / a.task / "repo.json"
    if not meta_file.is_file():
        print(f"verify_real.py: {a.task} is not a real-repo task", file=sys.stderr)
        return 2
    meta = json.loads(meta_file.read_text())
    tmp = Path(tempfile.mkdtemp(prefix=f"verify-{a.task}-", dir=a.workdir))
    repo = tmp / "repo"
    summary = {"task": a.task, "commit": meta["commit"][:12], "fix_commit": meta["fix_commit"][:12]}
    try:
        fetch_commits(meta["url"], [meta["commit"], meta["fix_commit"]], repo)
        p = sh(["git", "-C", str(repo), "checkout", "-q", "-B", "bench/base", meta["commit"]])
        if p.returncode:
            raise Fail(f"checkout failed: {p.stderr.strip()}")
        name = json.loads((repo / "package.json").read_text()).get("name")
        if name != meta.get("package"):
            raise Fail(f"package.json names {name!r}, repo.json's package is "
                       f"{meta.get('package')!r}")
        missing = [f for f in meta["hidden_files"]
                   if sh(["git", "-C", str(repo), "cat-file", "-e",
                          f"{meta['fix_commit']}:{f}"]).returncode]
        if missing:
            raise Fail(f"not at {meta['fix_commit'][:12]}: {missing}")
        diff = sh(["git", "-C", str(repo), "diff", "--binary", meta["commit"], meta["fix_commit"]])
        if diff.returncode or not diff.stdout:
            raise Fail(f"no diff between the commits: {diff.stderr.strip()}")
        summary["reference_files"] = sh(["git", "-C", str(repo), "diff", "--name-only",
                                         meta["commit"], meta["fix_commit"]]).stdout.split()
        f2p = set(meta["fail_to_pass"])
        base = grade(a.task, repo, tmp / "base.json")
        p = subprocess.run(["git", "-C", str(repo), "apply", "--index"], input=diff.stdout,
                           capture_output=True, text=True, check=False)
        if p.returncode:
            raise Fail(f"the fix diff doesn't apply: {p.stderr.strip()}")
        ref = grade(a.task, repo, tmp / "reference.json")
        for label, v in (("base", base), ("reference", ref)):
            h = v.get("hidden") or {}
            summary[label] = {"hidden_passed": h.get("passed"), "hidden_total": h.get("total"),
                              "fail_to_pass_passed": h.get("fail_to_pass_passed"),
                              "fail_to_pass_total": h.get("fail_to_pass_total"),
                              "fail_to_pass_missing": h.get("fail_to_pass_missing"),
                              "failed": len(h.get("failed_names") or [])}
        base_failed = set((base.get("hidden") or {}).get("failed_names") or [])
        ref_failed = set((ref.get("hidden") or {}).get("failed_names") or [])
        checks = {f"check: {name}" for name in meta.get("hidden_checks") or {}}
        summary["base_fails_exactly_fail_to_pass"] = base_failed - checks == f2p
        summary["reference_fails"] = sorted(ref_failed)[:10]
        summary["ok"] = holds(base_failed, ref_failed, f2p, checks,
                              summary["reference"]["fail_to_pass_passed"])
    except Fail as exc:
        summary["error"] = str(exc)
        print(json.dumps(summary, indent=1))
        return 2
    finally:
        if a.keep:
            print(f"verify_real.py: kept {tmp}", file=sys.stderr)
        else:
            shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps(summary, indent=1))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
