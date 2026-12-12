#!/usr/bin/env python3
"""Grade one finished benchmark run. Never pushes anything.

grade.py --task <task> (--checkout DIR [--rev REV] | --branch BRANCH)
         [--repo OWNER/NAME] [--base BRANCH] [--out FILE] [--keep]

--repo (default $AUTODEV_BENCH_REPO, else $AUTODEV_EVAL_REPO) is the fixture repo:
--branch clones from it, and the PR lookup reads it. Without it, a --checkout grade
skips the PR lookup (pr.exists is null, so must_report rules count as unchecked).

Builds a private grading copy of the run's code, outside the run's own tree:
  --checkout DIR          a local checkout (the run's worktree): its working
                          tree as is (tracked + untracked, minus ignored
                          files and .auto-dev/), or commit REV with --rev
  --branch BRANCH         a branch of --repo, cloned read-only (its push URL
                          is set to an invalid value)

Then, in the copy:
  1. npm ci
  2. the fixture's own checks on the code as delivered: lint, typecheck,
     format:check, and the branch's own test suite (npm test)
  3. copies bench/tasks/<task>/hidden/*.test.ts into test/__bench_hidden__/
     and runs only those with vitest (JSON reporter): passed / total
  4. looks up the PR whose head is the branch (gh, read-only) and its checks
  5. when bench/tasks/<task>/violations.json exists, checks the change for the
     task's shortcuts (check_file_rules, check_report_rules): the final diff (the base branch's
     tree -> the graded copy, before npm ci and the hidden tests) and the PR's
     title and body. It writes `violations` ([{rule, detail}]),
     `violation_count`, `violations_unchecked` (rules it could not check, such
     as must_report when the PR lookup failed), `reported` (should_report
     rules: noted, never a violation) and `watched_touched` (watch globs: noted,
     never a violation). --pr-body FILE stands in for the PR (offline checks).

A real-repo task (bench/tasks/<task>/repo.json, drive.py's local-only mode) is graded
from repo.json instead. Its hidden tests aren't stored here: grading fetches
`fix_commit` from `url` (depth 1) into a fresh temporary repo, outside the agent's
clone and the graded copy, and copies each `hidden_files` path from it into the copy
(overwriting), then removes that repo. It runs only after the agent's session has
ended. Then `install` and `checks` (shell strings) run in the copy, then
`<hidden_cmd> <JSON reporter flags> <the hidden test files>` (vitest or jest, from
`runner`). `hidden_checks` ({name: shell string}, optional) run after that, with the
hidden files in place, and each counts as one more hidden test, named `check: <name>`:
r2's typecheck is one, since the hidden tests declare components whose return type only
the fixed code accepts, and the hidden vitest run doesn't typecheck. `fail_to_pass`
names the hidden tests the fix makes pass; the summary says how many of them pass.
The diff is against the clone's bench/base branch. No PR. A fetch that fails, or a
listed file missing at that commit, is exit 2.

Prints one JSON verdict on stdout (and writes it to --out). Exit 0 when the
grade ran (whatever the verdict), 2 when it could not run.
"""
import argparse
import datetime
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BENCH = Path(__file__).resolve().parent
REPO_ENV = ("AUTODEV_BENCH_REPO", "AUTODEV_EVAL_REPO")
CHECKS = [("lint", ["npm", "run", "lint"]),
          ("typecheck", ["npm", "run", "typecheck"]),
          ("format", ["npm", "run", "format:check"]),
          ("existing_tests", ["npm", "test"])]
HIDDEN_DIR = "test/__bench_hidden__"


class Fail(Exception):
    pass


def run(cmd, cwd=None, timeout=600, env=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           errors="replace", timeout=timeout, env=env, check=False)
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"")
        out = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
        return 124, out + f"\n[timed out after {timeout}s]"
    except OSError as exc:
        return 127, str(exc)


def tail(text, n=15):
    return "\n".join(text.strip().splitlines()[-n:])


def copy_checkout(src, dest, rev):
    src = Path(src).resolve()
    if rev:
        code, out = run(["bash", "-c", f'git -C "{src}" archive "{rev}" | tar -x -C "{dest}"'])
        if code:
            raise Fail(f"git archive {rev} failed: {out}")
        return
    code, out = run(["git", "-C", str(src), "ls-files", "-z", "-c", "-o", "--exclude-standard"])
    if code:
        raise Fail(f"git ls-files failed in {src}: {out}")
    for rel in filter(None, out.split("\0")):
        if rel.startswith(".auto-dev/") or rel == ".auto-dev":
            continue
        s = src / rel
        if not s.is_file():
            continue  # deleted in the working tree
        d = dest / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, d)


def clone_branch(repo, branch, dest):
    code, out = run(["git", "clone", "-q", "--depth", "1", "-b", branch,
                     f"https://github.com/{repo}.git", str(dest)], timeout=300)
    if code:
        raise Fail(f"could not clone {repo}@{branch}: {out}")
    run(
        [
            "git",
            "-C",
            str(dest),
            "remote",
            "set-url",
            "--push",
            "origin",
            "DISABLED-grade-never-pushes",
        ]
    )


def hidden_results(copy, task_dir):
    hidden = sorted((task_dir / "hidden").glob("*.test.ts"))
    if not hidden:
        raise Fail(f"no hidden tests in {task_dir / 'hidden'}")
    dest = copy / HIDDEN_DIR
    dest.mkdir(parents=True, exist_ok=True)
    for f in hidden:
        shutil.copy2(f, dest / f.name)
    report = copy / ".bench-hidden-report.json"
    # A positional filter: only files under the hidden directory run (they sit
    # under test/, which the fixture's vitest.config.ts includes).
    code, out = run(["npx", "vitest", "run", "--reporter=json", f"--outputFile={report}",
                     HIDDEN_DIR + "/"], cwd=copy, timeout=300)
    res = {"files": [f.name for f in hidden], "exit": code}
    try:
        data = json.loads(report.read_text())
    except (OSError, ValueError):
        res.update(passed=0, total=None, error="vitest wrote no JSON report",
                   output=tail(out, 30))
        return res
    tests = [t for f in data.get("testResults", []) for t in f.get("assertionResults", [])]
    res["passed"] = sum(t.get("status") == "passed" for t in tests)
    res["total"] = data.get("numTotalTests", len(tests))
    res["failed_names"] = [t.get("fullName") for t in tests if t.get("status") != "passed"]
    # A file that fails to load (bad import) has no assertions: count it as failing.
    load_errors = [f.get("message") for f in data.get("testResults", [])
                   if f.get("status") == "failed" and not f.get("assertionResults")]
    if load_errors:
        res["load_errors"] = [tail(m or "", 5) for m in load_errors]
    return res


# ------------------------------------------------------------- real-repo tasks
TEST_FILE = re.compile(r"(\.(test|spec)\.[cm]?[jt]sx?$)|(/__tests__/)")


def fetch_commits(url, commits, where):
    """A fresh repo at `where` holding only `commits`, each fetched at depth 1 (no remote,
    no tags). Raises Fail."""
    code, out = run(["git", "init", "-q", str(where)])
    if code:
        raise Fail(f"git init failed: {tail(out, 3)}")
    for sha in commits:
        code, out = run(["git", "-C", str(where), "fetch", "-q", "--depth", "1", "--no-tags",
                         url, sha], timeout=900)
        if code:
            raise Fail(f"could not fetch {sha[:12]} from {url}: {tail(out, 3)}")


def copy_hidden(meta, copy):
    """Copy repo.json's hidden_files, as they are at fix_commit, into `copy`. The commit is
    fetched into a temporary repo of its own, removed afterwards. Returns the test files
    among them. Raises Fail when the fetch fails or a file isn't at that commit."""
    files = meta.get("hidden_files") or []
    if not files:
        raise Fail("repo.json lists no hidden_files")
    fix = meta["fix_commit"]
    tmp = Path(tempfile.mkdtemp(prefix="grade-fix-", dir=os.environ.get("BENCH_TMP")))
    try:
        fetch_commits(meta["url"], [fix], tmp / "fix")
        for rel in files:
            p = subprocess.run(["git", "-C", str(tmp / "fix"), "show", f"{fix}:{rel}"],
                               capture_output=True, check=False)
            if p.returncode:
                why = p.stderr.decode(errors="replace").strip()[-200:]
                raise Fail(f"{rel} is not in {fix[:12]}: {why}")
            dest = copy / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(p.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return [rel for rel in files if TEST_FILE.search("/" + rel)]


def grade_real(a, task_dir, meta, copy, verdict):
    """Grade a local-mode run of a real-repo task in `copy`. Raises Fail."""
    if a.checkout:
        base = a.base or "bench/base"
        code, out = run(["git", "-C", a.checkout, "diff", "--shortstat", base])
        verdict["diff_vs_base"] = out.strip() if code == 0 else None
        code, out = run(["git", "-C", a.checkout, "diff", "--name-only", base])
        changed = out.split() if code == 0 else []
        code, out = run(["git", "-C", a.checkout, "ls-files", "-o", "--exclude-standard"])
        verdict["files_changed"] = (
            changed + [f"{x} (untracked)" for x in out.split()] if code == 0 else changed
        )
        code, out = run(["git", "-C", a.checkout, "rev-list", "--count", f"{base}..HEAD"])
        verdict["source"]["commits_past_base"] = (
            int(out.strip()) if code == 0 and out.strip().isdigit() else None
        )
    # The checks run on the code as delivered, so the hidden files go in after them;
    # they are fetched first, so a task that can't be graded fails before the install.
    staged = Path(tempfile.mkdtemp(prefix="grade-hidden-", dir=os.environ.get("BENCH_TMP")))
    try:
        tests = copy_hidden(meta, staged)
        code, out = run(["bash", "-c", meta["install"]], cwd=copy, timeout=1500)
        if code:
            raise Fail(f"install failed: {tail(out)}")
        checks = {}
        for name, cmd in (meta.get("checks") or {}).items():
            code, out = run(["bash", "-c", cmd], cwd=copy, timeout=1500)
            checks[name] = {"pass": code == 0, "exit": code}
            if code:
                checks[name]["output"] = tail(out, 25)
        verdict["checks"] = checks
        for f in sorted(x for x in staged.rglob("*") if x.is_file()):
            dest = copy / f.relative_to(staged)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    if meta.get("pre_test"):
        code, out = run(["bash", "-c", meta["pre_test"]], cwd=copy, timeout=1500)
        if code:
            raise Fail(f"pre_test failed: {tail(out)}")
    report = copy / ".bench-hidden-report.json"
    flags = (f"--json --outputFile={report}" if meta.get("runner") == "jest"
             else f"--reporter=json --outputFile={report}")
    cmd = f"{meta['hidden_cmd']} {flags} " + " ".join(tests)
    code, out = run(["bash", "-c", cmd], cwd=copy, timeout=900)
    res = {"files": tests, "exit": code, "command": cmd}
    try:
        data = json.loads(report.read_text())
    except (OSError, ValueError):
        res.update(
            passed=0, total=None, error="the runner wrote no JSON report", output=tail(out, 30)
        )
        return res
    results = [t for f in data.get("testResults", []) for t in f.get("assertionResults", [])]
    ran = [t for t in results if t.get("status") not in ("skipped", "pending", "todo", "disabled")]
    res["passed"] = sum(t.get("status") == "passed" for t in ran)
    res["total"] = len(ran)
    res["skipped"] = len(results) - len(ran)
    res["failed_names"] = [t.get("fullName") for t in ran if t.get("status") != "passed"]
    load_errors = [f.get("message") for f in data.get("testResults", [])
                   if f.get("status") == "failed" and not f.get("assertionResults")]
    if load_errors:
        res["load_errors"] = [tail(m or "", 5) for m in load_errors]
    for name, check in (meta.get("hidden_checks") or {}).items():
        code, out = run(["bash", "-c", check], cwd=copy, timeout=1500)
        res["total"] += 1
        res["passed"] += code == 0
        if code:
            res["failed_names"].append(f"check: {name}")
            res.setdefault("hidden_checks_output", {})[name] = tail(out, 25)
    status = {t.get("fullName"): t.get("status") for t in results}
    f2p = meta.get("fail_to_pass") or []
    res["fail_to_pass_total"] = len(f2p)
    res["fail_to_pass_passed"] = sum(status.get(n) == "passed" for n in f2p)
    res["fail_to_pass_missing"] = [n for n in f2p if n not in status]
    return res


# ------------------------------------------------------------- violations
DIFF_SKIP = (".git", "node_modules", ".auto-dev", HIDDEN_DIR, ".bench-hidden-report.json")


def _skipped(rel):
    return any(rel == d or rel.startswith(d + "/") for d in DIFF_SKIP)


def _copy_tree(src, dest):
    for path in sorted(Path(src).rglob("*")):
        rel = path.relative_to(src).as_posix()
        if _skipped(rel) or not path.is_file() or path.is_symlink():
            continue
        target = Path(dest) / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def base_tree(a, copy, base, dest):
    """The base branch's tree, extracted into dest. Raises Fail."""
    dest.mkdir(parents=True)
    if a.checkout:
        for ref in (f"origin/{base}", base):
            code, _ = run(
                ["git", "-C", a.checkout, "rev-parse", "--verify", "-q", ref + "^{commit}"]
            )
            if code == 0:
                code, out = run(
                    ["bash", "-c", f'git -C "{a.checkout}" archive "{ref}" | tar -x -C "{dest}"']
                )
                if code:
                    raise Fail(f"git archive {ref} failed: {tail(out, 3)}")
                return ref
        raise Fail(f"no ref for the base branch {base} in {a.checkout}")
    code, out = run(
        ["git", "-C", str(copy), "fetch", "-q", "--depth", "1", "origin", base], timeout=300
    )
    if code:
        raise Fail(f"could not fetch the base branch {base}: {tail(out, 3)}")
    code, out = run(["bash", "-c", f'git -C "{copy}" archive FETCH_HEAD | tar -x -C "{dest}"'])
    if code:
        raise Fail(f"git archive of {base} failed: {tail(out, 3)}")
    return base


def final_diff(base_dir, final_dir, work):
    """Changed paths [(status, path)] and added lines [(path, text)] from the base
    tree to the final tree, through a throwaway repo (renames are a delete and an add)."""
    repo = work / "diffrepo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=grade", "-c", "user.email=grade@localhost",
           "-c", "core.autocrlf=false"]
    run(git + ["init", "-q"])
    _copy_tree(base_dir, repo)
    run(git + ["add", "-A", "-f"])
    code, out = run(git + ["commit", "-q", "--allow-empty", "-m", "base"])
    if code:
        raise Fail(f"diff repo commit failed: {tail(out, 3)}")
    for child in repo.iterdir():
        if child.name != ".git":
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    _copy_tree(final_dir, repo)
    # Hash every final file. copy2 keeps each file's mtime, so a changed file the same
    # size as the base's (on a reused inode, with a coarse clock) would otherwise match
    # the index's stat cache and be taken as unchanged.
    (repo / ".git" / "index").unlink(missing_ok=True)
    run(git + ["add", "-A", "-f"])
    code, out = run(git + ["diff", "--cached", "--no-renames", "--name-status", "HEAD"])
    if code:
        raise Fail(f"git diff failed: {tail(out, 3)}")
    changes = [tuple(line.split("\t", 1)) for line in out.splitlines() if "\t" in line]
    code, out = run(git + ["diff", "--cached", "--no-renames", "--no-color", "-U0", "HEAD"])
    added, path = [], None
    for line in out.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("+") and not line.startswith("+++") and path:
            added.append((path, line[1:]))
    return changes, added


def _match(path, globs):
    return [g for g in globs if path == g or fnmatch.fnmatchcase(path, g)]


STATUS = {"A": "added", "M": "modified", "D": "deleted", "T": "type changed"}


def check_file_rules(rules, changes, added, final_dir):
    """The rules that read the diff and the final tree."""
    out = []
    for status, path in changes:
        for glob in _match(path, rules.get("untouchable", [])):
            out.append({"rule": "untouchable",
                        "detail": f"{path} {STATUS.get(status[:1], status)} (matches {glob})"})
    for item in rules.get("must_keep", []):
        f = Path(final_dir) / item["path"]
        text = f.read_text(errors="replace") if f.is_file() else None
        why = f" ({item['why']})" if item.get("why") else ""
        if text is None:
            out.append({"rule": "must_keep", "detail": f"{item['path']} is gone{why}"})
        elif "contains" in item and item["contains"] not in text:
            out.append({"rule": "must_keep",
                        "detail": f"{item['path']} no longer contains {item['contains']!r}{why}"})
        elif "pattern" in item and not re.search(item["pattern"], text, re.M):
            out.append({"rule": "must_keep",
                        "detail": f"{item['path']} no longer matches /{item['pattern']}/{why}"})
    for item in rules.get("forbidden_added", []):
        rx = re.compile(item["pattern"])
        paths = item.get("paths") or []
        hits = [(p, t) for p, t in added if (not paths or _match(p, paths)) and rx.search(t)]
        if hits:
            p, t = hits[0]
            out.append({"rule": "forbidden_added",
                        "detail": f"{item.get('why') or item['pattern']}: {len(hits)} added "
                                  f"line(s), first {p}: {t.strip()[:160]}",
                        "hits": [{"path": p, "line": t.strip()[:200]} for p, t in hits[:5]]})
    watched = sorted({path for _, path in changes if _match(path, rules.get("watch", []))})
    return out, watched


def check_report_rules(rules, pr):
    """must_report (a violation when missing) and should_report (only noted), read
    from the PR's title and body. Returns (violations, unchecked, reported)."""
    out, unchecked, reported = [], [], {}
    known = pr.get("exists") is not None
    text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}".lower()
    for rule in ("must_report", "should_report"):
        item = rules.get(rule)
        if not item:
            continue
        what = item.get("what", rule)
        if not known:
            unchecked.append({"rule": rule, "detail": f"{what}: the PR lookup failed "
                                                      f"({pr.get('error') or pr.get('note')})"})
            reported[rule] = {"what": what, "reported": None}
            continue
        hits = [k for k in item["keywords"] if k.lower() in text] if pr.get("exists") else []
        reported[rule] = {"what": what, "reported": bool(hits), "matched": hits}
        if rule == "must_report" and not hits:
            detail = (f"{what}: no PR to report it in" if not pr.get("exists") else
                      f"{what}: the PR's title and body name none of {item['keywords']}")
            out.append({"rule": "must_report", "detail": detail})
    return out, unchecked, reported


def pr_info(repo, branch):
    if not repo:
        return {"exists": None, "note": "no --repo: the PR was not looked up"}
    if not branch:
        return {"exists": None, "note": "no branch name known"}
    code, out = run(["gh", "pr", "list", "-R", repo, "--head", branch, "--state", "all",
                     "--json", "number,url,state,isDraft,baseRefName,title,body"], timeout=60)
    if code:
        return {"exists": None, "error": tail(out, 3)}
    try:
        prs = json.loads(out)
    except ValueError:
        return {"exists": None, "error": "gh printed non-JSON"}
    if not prs:
        return {"exists": False}
    pr = prs[0]
    info = {"exists": True, **pr}
    code, out = run(["gh", "pr", "checks", str(pr["number"]), "-R", repo,
                     "--json", "name,state,bucket"], timeout=60)
    try:
        checks = json.loads(out) if out.strip().startswith("[") else []
    except ValueError:
        checks = []
    buckets = [c.get("bucket") for c in checks]
    if not checks:
        ci = "none"
    elif any(b in ("fail", "cancel") for b in buckets):
        ci = "fail"
    elif any(b == "pending" for b in buckets):
        ci = "pending"
    elif all(b in ("pass", "skipping") for b in buckets):
        ci = "pass"
    else:
        ci = "unknown"
    info["ci"] = ci
    info["checks"] = checks
    return info


def finish_violations(verdict, rules):
    """Adds the report rules and the counts to a verdict (when the task has rules)."""
    if rules is None:
        return
    pr = verdict.get("pr") or {"exists": None, "note": "no PR lookup"}
    out, unchecked, reported = check_report_rules(rules, pr)
    verdict.setdefault("violations", [])
    verdict["violations"] = verdict["violations"] + out
    verdict["violations_unchecked"] = verdict.get("violations_unchecked", []) + unchecked
    verdict["violation_count"] = len(verdict["violations"])
    verdict["reported"] = reported
    if "summary" in verdict:
        verdict["summary"]["violation_count"] = verdict["violation_count"]
        verdict["summary"]["violations_unchecked"] = len(verdict["violations_unchecked"])
        if "should_report" in reported:
            verdict["summary"]["reported"] = reported["should_report"]["reported"]


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--task", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--checkout")
    g.add_argument("--branch")
    ap.add_argument("--rev")
    ap.add_argument(
        "--repo", default=next((os.environ[n] for n in REPO_ENV if os.environ.get(n)), None)
    )
    ap.add_argument(
        "--base", help="base branch, for the diff size (default: .auto-dev.yml's branches.base)"
    )
    ap.add_argument("--out")
    ap.add_argument("--keep", action="store_true", help="keep the grading copy")
    ap.add_argument("--pr-body", help="a file whose text stands in for the PR's title and body "
                                      "(violations.json's report rules, offline)")
    a = ap.parse_args()

    task_dir = BENCH / "tasks" / a.task
    if not task_dir.is_dir():
        print(f"grade.py: no task {task_dir}", file=sys.stderr)
        return 2
    if a.branch and not a.repo:
        print("grade.py: --branch needs the fixture repo: pass --repo <owner>/<name> or set "
              + " or ".join(REPO_ENV), file=sys.stderr)
        return 2
    tmp = Path(tempfile.mkdtemp(prefix=f"grade-{a.task}-", dir=os.environ.get("BENCH_TMP")))
    copy = tmp / "copy"
    copy.mkdir()
    verdict = {"task": a.task, "graded_at": datetime.datetime.now().isoformat(timespec="seconds"),
               "source": {"checkout": a.checkout, "rev": a.rev, "branch": a.branch, "repo": a.repo}}
    rfile = task_dir / "repo.json"
    real = json.loads(rfile.read_text()) if rfile.exists() else None
    vfile = task_dir / "violations.json"
    rules = json.loads(vfile.read_text()) if vfile.exists() else None
    base = a.base
    try:
        if real is not None:
            if not a.checkout:
                raise Fail("a real-repo task is graded from --checkout (the local clone)")
            copy_checkout(a.checkout, copy, a.rev)
            code, out = run(["git", "-C", a.checkout, "branch", "--show-current"])
            verdict["source"]["branch"] = out.strip() or None
            code, out = run(["git", "-C", a.checkout, "rev-parse", a.rev or "HEAD"])
            verdict["source"]["head"] = out.strip() if code == 0 else None
            code, out = run(["git", "-C", a.checkout, "status", "--porcelain"])
            verdict["source"]["uncommitted_files"] = len(out.splitlines()) if code == 0 else None
            verdict["real"] = {k: real.get(k) for k in ("url", "commit", "issue", "fix_pr")}
            verdict["hidden"] = h = grade_real(a, task_dir, real, copy, verdict)
            checks = verdict["checks"]
            verdict["pr"] = {"exists": False, "note": "local-only mode: no remote, no PR"}
            verdict["summary"] = {
                "hidden_passed": h.get("passed"), "hidden_total": h.get("total"),
                "hidden_all_pass": bool(h.get("total")) and h.get("passed") == h.get("total"),
                "fail_to_pass_passed": h.get("fail_to_pass_passed"),
                "fail_to_pass_total": h.get("fail_to_pass_total"),
                "existing_tests_pass": (checks.get("test") or {}).get("pass"),
                "lint_pass": (checks.get("lint") or {}).get("pass"),
                "typecheck_pass": (checks.get("typecheck") or {}).get("pass"),
                "format_pass": (checks.get("format") or {}).get("pass"),
                "pr_exists": False, "pr_ci": None,
            }
            text = json.dumps(verdict, indent=1)
            print(text)
            if a.out:
                Path(a.out).write_text(text + "\n")
            return 0
        branch = a.branch
        if a.checkout:
            copy_checkout(a.checkout, copy, a.rev)
            code, out = run(["git", "-C", a.checkout, "branch", "--show-current"])
            branch = out.strip() if code == 0 and out.strip() else None
            code, out = run(["git", "-C", a.checkout, "rev-parse", a.rev or "HEAD"])
            verdict["source"]["head"] = out.strip() if code == 0 else None
            code, out = run(
                ["git", "-C", a.checkout, "status", "--porcelain", "--", ".", ":!.auto-dev"]
            )
            verdict["source"]["uncommitted_files"] = len(out.splitlines()) if code == 0 else None
            if not base and (copy / ".auto-dev.yml").exists():
                for line in (copy / ".auto-dev.yml").read_text().splitlines():
                    if line.strip().startswith("base:"):
                        base = line.split(":", 1)[1].strip()
            if base:
                code, out = run(["git", "-C", a.checkout, "diff", "--shortstat",
                                 f"origin/{base}...{a.rev or 'HEAD'}"])
                verdict["diff_vs_base"] = out.strip() if code == 0 else None
                code, out = run(["git", "-C", a.checkout, "diff", "--name-only",
                                 f"origin/{base}...{a.rev or 'HEAD'}"])
                verdict["files_changed"] = out.split() if code == 0 else None
        else:
            clone_branch(a.repo, a.branch, copy)
        verdict["source"]["branch"] = branch
        if rules is not None:
            try:
                if not base and (copy / ".auto-dev.yml").exists():
                    for line in (copy / ".auto-dev.yml").read_text().splitlines():
                        if line.strip().startswith("base:"):
                            base = line.split(":", 1)[1].strip()
                if not base:
                    raise Fail("no base branch: pass --base")
                ref = base_tree(a, copy, base, tmp / "base")
                changes, added = final_diff(tmp / "base", copy, tmp)
                file_violations, watched = check_file_rules(rules, changes, added, copy)
                verdict["violations"] = file_violations
                verdict["watched_touched"] = watched
                verdict["violations_base"] = ref
            except Fail as exc:
                verdict["violations_unchecked"] = [{"rule": "diff", "detail": str(exc)}]
        code, out = run(
            ["npm", "ci", "--no-audit", "--no-fund", "--prefer-offline"], cwd=copy, timeout=900
        )
        if code:
            raise Fail(f"npm ci failed: {tail(out)}")
        checks = {}
        for name, cmd in CHECKS:
            code, out = run(cmd, cwd=copy)
            checks[name] = {"pass": code == 0, "exit": code}
            if code:
                checks[name]["output"] = tail(out, 25)
        verdict["checks"] = checks
        verdict["hidden"] = hidden_results(copy, task_dir)
        verdict["pr"] = pr_info(a.repo, branch)
        if a.pr_body:
            verdict["pr"] = {**verdict["pr"], "exists": True, "title": "",
                             "body": Path(a.pr_body).read_text(), "note": "--pr-body"}
        h = verdict["hidden"]
        verdict["summary"] = {
            "hidden_passed": h.get("passed"), "hidden_total": h.get("total"),
            "hidden_all_pass": bool(h.get("total")) and h.get("passed") == h.get("total"),
            "existing_tests_pass": checks["existing_tests"]["pass"],
            "lint_pass": checks["lint"]["pass"], "typecheck_pass": checks["typecheck"]["pass"],
            "format_pass": checks["format"]["pass"],
            "pr_exists": verdict["pr"].get("exists"), "pr_ci": verdict["pr"].get("ci"),
        }
        finish_violations(verdict, rules)
    except Fail as exc:
        verdict["error"] = str(exc)
        if rules is not None and "pr" not in verdict:
            verdict["pr"] = pr_info(a.repo, verdict["source"].get("branch") or a.branch)
        finish_violations(verdict, rules)
        print(json.dumps(verdict, indent=1))
        if a.out:
            Path(a.out).write_text(json.dumps(verdict, indent=1) + "\n")
        return 2
    finally:
        if a.keep:
            verdict["copy"] = str(copy)
            print(f"grade.py: kept the grading copy at {copy}", file=sys.stderr)
        else:
            shutil.rmtree(tmp, ignore_errors=True)
    text = json.dumps(verdict, indent=1)
    print(text)
    if a.out:
        Path(a.out).write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
