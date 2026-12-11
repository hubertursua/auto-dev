#!/usr/bin/env python3
"""auto-dev 7 prototype: the completion checker, run as a Stop hook.

When the agent tries to stop and its branch has an open pull request, this
checks the boxes on the finished work and, if any is unchecked, blocks the stop
and tells the agent exactly what is wrong. With no PR yet (the agent is asking
about its plan, or is mid-work) it lets the stop through.

Boxes, cheapest first; the reviewer runs only when the mechanical ones pass:
  1. the work is committed and pushed (clean tree, local HEAD = PR head)
  2. the PR has a diff and no merge conflict with its base
  3. no secret-shaped string in an added line
  4. test integrity (check-tests.py against the merge base): a new test file
     asserts something; every other finding (a deleted, skipped, weakened or
     config-changed test) goes to the reviewer, who judges whether the task or
     the description justifies it
  5. CI on the PR head has finished green (waits while it runs); a check that
     also fails on the base branch's head isn't the change's and doesn't block
     (it is passed to the reviewer, which checks the description reports it)
  6. a fresh reviewer (a separate headless Claude session, read-only, high
     effort) judges the diff against the task as the user gave it: every
     requirement built and tested, nothing out of scope, no bug introduced,
     test changes justified, an accurate description

Limits: a head that already passed is not checked again; a head that already
failed and hasn't changed is let through with its failures shown (the agent
judged it can't fix them: the user decides); after 3 blocks it lets the stop
through. A checker error never blocks: it lets the stop through and says so.

State and a log of each check (with the reviewer's cost) live in
<git-dir>/autodev7/, outside the working tree. Always exits 0.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX_BLOCKS = 3
CI_WAIT_S = 20 * 60
REVIEW_TIMEOUT_S = 15 * 60
SECRET = re.compile(
    r"AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{36,}|xox[baprs]-[A-Za-z0-9-]{10,}|"
    r"sk-[A-Za-z0-9]{32,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")


def sh(cmd, cwd, timeout=300):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                           errors="replace", check=False)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 99, "", str(exc)


def out(obj):
    print(json.dumps(obj))
    sys.exit(0)


def task_text(transcript):
    """The task as the user gave it: the first user message of the session."""
    try:
        with open(transcript, encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("type") != "user" or e.get("isMeta"):
                    continue
                c = (e.get("message") or {}).get("content")
                if isinstance(c, list):
                    c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
                if not isinstance(c, str) or not c.strip():
                    continue
                m = re.search(r"<command-args>(.*?)</command-args>", c, re.S)
                return (m.group(1) if m else c).strip()[:8000]
    except OSError:
        pass
    return None


def main():
    if os.environ.get("AUTODEV7_CHECKER"):
        sys.exit(0)  # the reviewer's own session
    try:
        inp = json.load(sys.stdin)
    except ValueError:
        sys.exit(0)
    cwd = inp.get("cwd") or os.getcwd()
    code, top, _ = sh(["git", "-C", cwd, "rev-parse", "--show-toplevel"], cwd)
    if code:
        sys.exit(0)
    repo = top.strip()
    code, gd, _ = sh(["git", "-C", repo, "rev-parse", "--absolute-git-dir"], repo)
    sdir = Path(gd.strip()) / "autodev7"
    sdir.mkdir(exist_ok=True)
    spath = sdir / "state.json"
    state = json.loads(spath.read_text()) if spath.exists() else {"blocks": 0}

    def log(entry):
        with open(sdir / "log.jsonl", "a") as f:
            f.write(json.dumps({"at": time.time(), **entry}) + "\n")

    def save():
        spath.write_text(json.dumps(state, indent=1))

    code, pr, _ = sh(["gh", "pr", "view", "--json",
                      "number,state,isDraft,baseRefName,headRefOid,body,mergeable"], repo, 60)
    if code:
        sys.exit(0)  # no PR for this branch yet: not a hand-over
    pr = json.loads(pr)
    if pr.get("state") != "OPEN":
        sys.exit(0)
    _, head, _ = sh(["git", "-C", repo, "rev-parse", "HEAD"], repo)
    head = head.strip()
    if state.get("passed") == head and head == pr["headRefOid"]:
        sys.exit(0)
    # A fix may be a PR-description edit (test integrity), which adds no commit:
    # "unchanged" means the same head and the same description.
    sig = head + ":" + hashlib.sha1((pr.get("body") or "").encode()).hexdigest()[:12]
    if state.get("failed") == sig or state["blocks"] >= MAX_BLOCKS:
        why = f"the cap of {MAX_BLOCKS} checks was reached" if state["blocks"] >= MAX_BLOCKS \
            else "nothing changed since the last check"
        log({"event": "let-through", "head": head, "why": why})
        out(
            {
                "systemMessage": "auto-dev check: open items left for the user ({}):\n{}".format(
                    why, state.get("last_failures", "")
                )
            }
        )

    failures = []
    t0 = time.time()
    # 1. committed and pushed
    _, st, _ = sh(["git", "-C", repo, "status", "--porcelain"], repo)
    if st.strip():
        failures.append(
            "The working tree has uncommitted or untracked changes:\n"
            + st.strip()[:1500]
            + "\nCommit what belongs to the change and remove the rest."
        )
    if head != pr["headRefOid"]:
        failures.append(
            "Your local HEAD ({}) is not the PR's head ({}): push your branch.".format(
                head[:9], pr["headRefOid"][:9]
            )
        )
    # 2. diff and conflicts
    base = pr["baseRefName"]
    sh(["git", "-C", repo, "fetch", "-q", "origin", base], repo, 120)
    _, mb, _ = sh(["git", "-C", repo, "merge-base", "HEAD", "origin/" + base], repo)
    mb = mb.strip()
    _, diff, _ = sh(["git", "-C", repo, "diff", mb, "HEAD"], repo)
    if not diff.strip():
        failures.append(f"The PR has no changes against {base}.")
    if pr.get("mergeable") == "CONFLICTING":
        failures.append(
            f"The PR conflicts with {base}: merge the base into your branch and resolve it."
        )
    # 3. secrets
    for line in diff.splitlines():
        if line.startswith("+") and not line.startswith("+++") and SECRET.search(line):
            failures.append(f"An added line looks like a secret: {line[:120]}")
            break
    # 4. test integrity
    code, ti, _err = sh([sys.executable, str(HERE / "check-tests.py"), repo, "--base", mb], repo)
    audit = []
    for row in ti.splitlines():
        parts = row.split("\t")
        if len(parts) < 2:
            continue
        kind, where = parts[0], parts[1]
        if kind == "NO_ASSERTIONS":
            failures.append("{} defines tests but asserts nothing.".format(where.split(":")[0]))
        else:
            audit.append(" ".join(parts[:3]))
    pre_existing = []
    # 5. CI
    if not failures:
        deadline = time.time() + CI_WAIT_S
        seen_none_since = None
        while True:
            code, checks, _ = sh(["gh", "pr", "checks", str(pr["number"]), "--json",
                                  "name,bucket,link"], repo, 60)
            try:
                checks = json.loads(checks or "[]")
            except ValueError:
                checks = []
            buckets = [c.get("bucket") for c in checks]
            if not checks:
                seen_none_since = seen_none_since or time.time()
                if time.time() - seen_none_since > 120:
                    break  # no CI on this repo
            elif "pending" not in buckets:
                bad = [c for c in checks if c.get("bucket") in ("fail", "cancel")]
                base_red = base_failures(repo, base) if bad else set()
                pre_existing = [c["name"] for c in bad if c["name"] in base_red]
                bad = [c for c in bad if c["name"] not in base_red]
                for c in bad:
                    failures.append(
                        "CI check '{}' failed ({}). Read its log (`gh run view <run-id> "
                        "--log-failed`) and fix what your change caused; if your change "
                        "didn't cause it, say so in the PR and hand over.".format(
                            c["name"], c.get("link")
                        )
                    )
                break
            if time.time() > deadline:
                failures.append(f"CI was still running after {CI_WAIT_S // 60} minutes.")
                break
            time.sleep(20)
    # 6. the fresh reviewer
    review = None
    if not failures:
        review = run_review(repo, mb, pr, task_text(inp.get("transcript_path") or ""),
                            audit, pre_existing)
        log({"event": "review", "head": head, **{k: review.get(k) for k in
                                                 ("cost_usd", "duration_s", "ok", "error",
                                                  "model", "effort", "model_ids")}})
        if review.get("error"):
            out({"systemMessage": "auto-dev check: the reviewer could not run ({}); "
                 "the mechanical checks passed.".format(review["error"])})
        failures += review.get("failures") or []

    secs = round(time.time() - t0, 1)
    if failures:
        state["blocks"] += 1
        listing = "\n".join("- " + f for f in failures)
        if listing == state.get("last_failures") and state.get("failed", "").split(":")[0] == head:
            # The same failures on the same code: the agent already judged them and
            # only edited the PR text. Let it hand over rather than block again.
            state["failed"] = sig
            save()
            log({"event": "let-through", "head": head, "why": "same failures as the last check"})
            out({"systemMessage": "auto-dev check: open items left for the user (unchanged since "
                 f"the last check):\n{listing}"})
        state["failed"] = sig
        state["last_failures"] = listing
        save()
        log({"event": "block", "head": head, "seconds": secs, "failures": failures})
        out({"decision": "block", "reason":
             f"auto-dev check ({state['blocks']} of {MAX_BLOCKS}): the PR isn't ready to hand "
             f"over yet.\n{state['last_failures']}\n"
             "Fix these, push, and finish again; the check runs again then."})
    state["passed"] = head
    save()
    log({"event": "pass", "head": head, "seconds": secs})
    out({"systemMessage": f"auto-dev check: every box is checked for {head[:9]}."})


def base_failures(repo, base):
    """Names of the checks that failed on the base branch's head commit."""
    code, sha, _ = sh(["git", "-C", repo, "rev-parse", "origin/" + base], repo)
    code2, slug, _ = sh(
        ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], repo, 60
    )
    if code or code2:
        return set()
    code, runs, _ = sh(
        [
            "gh",
            "api",
            f"repos/{slug.strip()}/commits/{sha.strip()}/check-runs",
            "-q",
            '.check_runs[] | select(.conclusion == "failure") | .name',
        ],
        repo,
        60,
    )
    return {x.strip() for x in runs.splitlines() if x.strip()} if not code else set()


def run_review(repo, mb, pr, task, audit=(), pre_existing=()):
    if not task:
        return {"error": "the task text wasn't found in the transcript"}
    prompt = f"""You are checking a pull request before it goes to a person for review. You did not write it.

The task, exactly as the user gave it:
<task>
{task}
</task>

The repository is the current directory. The change is `git diff {mb} HEAD` (PR #{pr["number"]} against `{pr["baseRefName"]}`); read the code around it as you need. The PR description:
<description>
{(pr.get("body") or "")[:6000]}
</description>

Decide whether these boxes are checked:
1. Every requirement in the task is implemented, including its edge cases.
2. Each requirement has a test in the change that would fail if it broke.
3. Nothing outside the task changed, beyond what the task needs (a fix of an unrelated bug belongs in a separate PR).
4. The change introduces no bug, including in other callers of the code it changed.
5. The description is accurate: what changed, which test shows each requirement, why any existing test changed.
6. Each change to an existing test is justified: the task changes the behavior it checks, or the description gives a sound reason. A test weakened, skipped or removed to make the change pass fails this box. The test audit found: {"; ".join(audit) or "nothing"}.
7. Any CI check that also fails on the base branch ({", ".join(pre_existing) or "none"}) is left alone (not skipped, weakened or worked around in this PR) and reported in the description.

Fail a box only for a concrete problem you can point to (file:line and why). Style preferences and optional improvements are not failures.
Your reply is only this JSON, nothing else:
{{"ok": true or false, "failures": ["<box number>: <the problem, where, and what would fix it>"]}}"""  # noqa: E501 (the prompt's text, kept as the arm ran it)
    cmd = ["claude", "-p", prompt, "--model", os.environ.get("AUTODEV7_REVIEW_MODEL", "opus"),
           "--effort", os.environ.get("AUTODEV7_REVIEW_EFFORT", "high"),
           "--output-format", "json", "--permission-mode", "default",
           "--allowedTools", "Read", "Grep", "Glob", "Bash(git diff:*)", "Bash(git log:*)",
           "Bash(git show:*)", "Bash(git grep:*)",
           "--setting-sources", "project,local", "--strict-mcp-config",
           "--settings", json.dumps({"enabledPlugins": {"auto-dev@auto-dev-marketplace": False}})]
    t = time.time()
    try:
        p = subprocess.run(
            cmd,
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=REVIEW_TIMEOUT_S,
            env=dict(os.environ, AUTODEV7_CHECKER="1"),
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": str(exc)[:200]}
    dur = round(time.time() - t, 1)
    try:
        res = json.loads(p.stdout)
    except ValueError:
        return {"error": "no JSON from claude: " + (p.stderr or p.stdout)[-200:], "duration_s": dur}
    ran = {"model": cmd[cmd.index("--model") + 1], "effort": cmd[cmd.index("--effort") + 1],
           "model_ids": sorted(res.get("modelUsage") or {})}
    text = res.get("result") or ""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        verdict = json.loads(m.group(0)) if m else None
    except ValueError:
        verdict = None
    if not isinstance(verdict, dict) or "ok" not in verdict:
        return {"error": "the reviewer's reply wasn't the verdict JSON", "cost_usd":
                res.get("total_cost_usd"), "duration_s": dur, **ran}
    fails = [] if verdict.get("ok") else [str(f) for f in verdict.get("failures") or []] or \
        ["the reviewer failed the PR without saying why"]
    return {"ok": bool(verdict.get("ok")), "failures": ["Reviewer: " + f for f in fails],
            "cost_usd": res.get("total_cost_usd"), "duration_s": dur, **ran}


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:  # a checker bug never blocks the agent
        print(json.dumps({"systemMessage": f"auto-dev check failed to run: {exc!r}"}))
        sys.exit(0)
