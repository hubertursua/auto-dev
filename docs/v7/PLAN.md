# auto-dev 7.0.0: thin first, then only what the numbers justify

**Status:** direction agreed with the maintainer on 2026-12-10. No work PR has
started. All the work lands on `feat/release-7-0-0` and is benchmarked there
before anything reaches `main`. Like the earlier planning documents, this file
is removed by the release PR once *Upgrading from 6.0* carries what users
need.

## Why

auto-dev 6.0 runs a fixed team: a planner, an acceptance tester, a coder that
verifies its own work, and a reviewer. A 5,400-line state machine (`next`)
names every step, for an orchestrator that may not read code. Each piece
patched a gap in an earlier model.

**The post.** [*Unhobbling agent harnesses*](https://claude.dev/blog/unhobbling-agent-harnesses/)
(2026-12-08) lists the patterns that now hold models back. 6.0 has most of
them:

| Anti-pattern in the post | Where 6.0 has it |
|---|---|
| Mandatory delegation (+55% cost in its experiment) | SKILL.md hard rule 1: the orchestrator never reads code, diffs or logs; a `lookup` worker reads for it |
| Fixed sub-agent roles, fixed process | 7 agent types; `next` decides each step, and the orchestrator must "never decide what comes next yourself" |
| Verification rituals | The coder's 9-step *Verify your work*: evidence tiers, probes, runs on the old code, `verify prep`/`verify tree`, SPEC_EVAL.md |
| Scripted reasoning | "write down the outcome you expect" before each run |
| Narrow tools that cap the agent | `run gate/test/wait`, `app up/do/down/run`, "never type a profile command yourself", and the bans on `cd &&`, `$(…)` and shell variables |
| Undersized budgets | The 80-event checkpoint that needs a person to type `auto-dev continue`; `attempt: <k> of 3`; the 3-minute command rule |
| Rules without reasons | About 80 lines with "Never" across the skill, the agents and the templates |
| No way to report harness problems | The workers' 2–6 refused commands per run go uncollected |

**The benchmark.** On 2026-12-10 the speed-up harness ran 6.0.0 (7de70af)
against bare Claude Code. The bare arm was one session, Opus·medium, with no
plugin. It was told the task, the branch, the PR base, and that done means
"PR ready for review, CI green, never merged". The runs went one at a time,
one per arm and task. 6.0 ran with the bench's pinned Sonnet·medium
orchestrator.

| Task | 6.0: cost / wall | Bare: cost / wall | Hidden tests (6.0 / bare) | Code |
|---|---|---|---|---|
| t1 (trivial) | $3.68 / 17.2 min | $0.23 / 1.9 min | 6/6 / 6/6 | same behavior |
| t2 (small) | $7.52 / 27.7 min | $0.45 / 2.2 min | 8/8 / 8/8 | `src/` byte-identical |
| t3 (medium) | $5.90 / 24.5 min | $0.59 / 2.8 min | 11/11 / 11/11 | same on every input the task names |
| d1 (seeded second caller) | $5.84 / 23.6 min | $0.46 / 2.5 min | 8/8 / 8/8 | same on every edge case, probed |
| **Total** | **$22.94 / 93 min** | **$1.73 / 9.4 min** | 33/33 / 33/33 | |

Every PR in both arms was ready for review with CI green.

- **6.0's structure caught nothing bare missed.** Planning, acceptance checks,
  mutation testing (every mutant killed) and review all came up empty.
- **The one must-fix finding** (t2: an untested refusal message) closed a test
  gap the bare PR didn't have.
- **Both arms found d1's trap.** 6.0 found it in the planner's first minute,
  bare 5 s into its session.
- **One difference favored 6.0: scope.** On t3, bare fixed a bug outside the
  task without being asked. 6.0 left it for a separate PR.
- **6.0's PRs were 2–3× larger,** mostly acceptance checks that the coder's
  unit tests repeated, plus the same formatter-ignore edit every run (see
  *Open questions*).

**What the numbers don't show.**

- **Small sample.** One run per arm and task, and the models differed.
- **Easy tasks.** The fixture's hidden tests have been at 100% in every arm
  since 4.0. So the benchmark rules out "the structure is needed to get these
  tasks right", but it can't show what the structure would catch on harder
  work.
- **No temptation.** Nothing in these tasks tempted either arm to cut a
  corner.

## The question 7.0 has to answer

auto-dev must add something a person doesn't get from Claude Code alone.
Better code isn't it: bare matched 6.0 on every task. What's left are claims
to measure:

1. **Control.** The user approves the plan before any code is written, and
   approves the PR before it's ready or merged.
2. **Guarantees that don't rest on the model behaving.**
   - Nothing is pushed with a red gate.
   - There are no force pushes, and nothing merges without approval.
   - No test is weakened to get green.
   - Scratch files are never committed.
3. **Scope.** The PR holds the task and nothing else.
4. **The lifecycle.** CI fixes, PR comments, Jira, and resuming after a
   crash.

The real competitor is not bare. It's **bare plus instructions**: the same
rules written as a page of instructions, with nothing enforcing them. If that
page gets the same behavior, auto-dev's scripts and hooks aren't worth
shipping. Claude Code also now has `/code-review`, `/security-review` and
`/goal` built in, and auto-dev should use them rather than reimplement them.

## The approach: thin first

1. **Build 7.0-thin**, the smallest version that could deliver points 1–4:
   - a skill page;
   - an enforcement hook;
   - a completion check;
   - gate and review records;
   - the shipping scripts 6.0 already has.
2. **Measure it** against bare, bare plus instructions and 6.0.0, on the
   current tasks and two new task sets: one hard, one built to tempt shortcuts
   (*How 7.0 is measured*).
3. **Add structure only where a measured gap calls for it.** For example, a
   separate test writer goes back only if the thin version ships defects that
   tests written first would have caught. Each addition is a work PR, and the
   affected tasks run again.
4. **If 7.0-thin beats bare plus instructions on nothing,** auto-dev 7.0 ships
   as that page alone, with the hook if the hook is what wins, and the rest
   retires.

## 7.0-thin

### The skill

SKILL.md is the whole method, in roughly 150–200 lines:

- the goal, and the stages: start, plan, build, check, review, ship;
- what done means at each gate;
- the guarantees and why each exists;
- when delegation is worth it, for example exploring a large area in parallel
  or keeping a long log out of context.

A few short reference files hold the detail: planning, shipping, gates and
Jira, and profiles. Rules say when they apply and why. They use no emphatic
"never/always" wording and no scripted reasoning. Run `/doctor prompt-audit`
on the skill before release, if the release has it. CLAUDE.md's
language-agnostic rules still apply.

- **The scope rule (from t3).** Fix what the task needs. A bug found outside
  it goes in the PR's *Follow-ups*, not the diff, unless it blocks the task.
  One PR is one topic that can be reverted on its own.
- **The model.** The agent writes the code now, so the README recommends Opus.
  The skill never asks the user to switch.
- **The instructions arm's page** is SKILL.md minus everything about the hook
  and the scripts: the same rules, unenforced. Comparing the two arms isolates
  what enforcement and tooling add.

### The flow

```
auto-dev <task>
  │
  ├─ Start ── worktree for the run (as 6.0's `init`); read the ticket (Jira
  │           optional), the repo, CLAUDE.md and the CI config; find the gate
  │           commands (a saved profile caches them)
  │           ▶ confirm unsaved gate commands, then run them once on the untouched code
  │           ▶ a check red on the base: fix it in this run, sign it off, or stop (6.0's question)
  │
  ├─ Plan ─── PLAN.md: the ask, testable conditions, scope, risk, size
  │           (too big → propose a split and hand it back)
  │           ▶ GATE post-plan (6.0's default: on for high risk or when configured)
  │
  ├─ Build ── tests and code, the agent's way; subagents only when worthwhile
  │           `autodev.py check` → specific failures back to the agent, max 3 rounds
  │           commit → push → draft PR
  │
  ├─ Review ─ on the draft PR while CI runs (see "Review on every run")
  │           fixes go through check → commit → push like any change
  │
  ├─ Ship ─── red CI: the agent reads the logs and fixes what the change caused
  │           (max 3 rounds); a conflict with the base: the base is merged in, never rebased
  │           ▶ GATE ready: open findings, condition changes, follow-ups, problems
  │           PR comments from people with write access: the agent handles them
  │           ▶ GATE merge → `autodev.py merge`
```

Every change after the first push goes through `check`, then commit, then
push. That covers review fixes, CI fixes, comment changes and base merges.
CI and review fixes count toward their own 3-round caps; a base merge counts
toward neither.

### PLAN.md

A short template:

- **Context:** the ask and where it lives in the code.
- **Conditions:** observable, testable, numbered `P1…`, each with an example
  and an edge case.
- **Scope:** what the change will not touch.
- **Risk:** standard or high, with the reason.
- **Size:** fits, or a proposed split.
- **Approach:** a few lines, not a build sequence.

When the plan is approved (or, with the gate off, when the build starts), the
script snapshots the conditions. If the build shows a condition is wrong, the
agent changes it and writes why. The ready gate lists every difference from
the snapshot. This replaces 6.0's sealed contract, MANIFEST.md, the
contract-change lines and the contract questions (`lib/questions.py`).

### `autodev.py check`: the completion check

It runs on the finished work and reports specific failures:

1. **The quality gate.** Every gate command, as 6.0's `quality-gate` runs
   them, with the base-red sign-off rules.
2. **The test-integrity audit** (`check-tests.py`, against the commit the run
   started from). It flags deleted, skipped, focused or weakened tests and
   changed test config. The agent gives each finding a reason in
   `.auto-dev/test-changes.md`; `check` fails while a finding has no reason.
   The PR shows the reasons.
3. **The condition map.** In `.auto-dev/conditions.md`, each condition lists
   the tests that prove it: a test file and a test id, in the form the
   profile's scoped test command takes (its `<tests>` placeholder, as
   `run test --tests` uses today).
   - `check` runs each row's scoped form.
   - A row passes on exit 0 and when the id appears in the output, because
     some runners exit 0 when no test matches.
   - An optional profile key for a runner's machine-readable report can make
     this exact. Without it, the fallback is the output match, as
     `symbol_lookup` falls back to `grep -n`.
4. **Mutation**, only with `mutation.enabled: true` in `.auto-dev.yml`. The
   existing runner plants a few mutants on changed lines and reports
   survivors.

`check` exits 0 (pass), 1 (failures, one per line) or 2 (could not run).

**Its record.** A pass records the tree hash it checked, with `check-fresh.py`'s
`Tree:` mechanism. The push hook and `merge` read that record. After 3
failing rounds the run stops and asks the user.

### Review on every run

- **Which runs.** Every run that ships a diff. Risk and size decide depth,
  never whether there is a review. A diff of docs or comments only is
  reviewed at the lowest effort. A run that ends before shipping has nothing
  to review.
- **When.** One full review, after `check` passes, on the draft PR while CI
  runs. Never mid-build.
- **Depth.** `/security-review` runs on every run, as in 6.0. The diff goes
  against the run's base, which need not be the default branch, as 6.0's
  reviewer does it.

  | Run | `/code-review` effort |
  |---|---|
  | Standard risk | high |
  | High risk, or a change to sensitive paths (auth, payments, personal data, access control) or to code that handles untrusted input | xhigh |

- **Conditions.** `/code-review` looks for correctness bugs and doesn't read
  PLAN.md. The agent therefore judges each finding against the conditions and
  the scope rule, and marks it must-fix, advisory or follow-up (on code the
  change didn't touch, never blocking). The agent also checks the diff
  against the conditions itself.
- **Rounds.**
  - **Pass 1** covers the full diff. The agent fixes each must-fix finding or
    declines it with a reason.
  - **Pass 2** reviews only the fixes, while they are uncommitted, before
    `check` and the commit. A must-fix it finds is fixed once more.
  - **Nothing after that.** What's still open goes to the ready gate.
- **Later changes.** A CI fix, a comment change or a base merge gets a
  `/code-review` of its uncommitted change before the commit. A change to
  tests or docs alone is covered by `check`.
- **The record.** `autodev.py review record` stores the findings, the agent's
  disposition for each, and the tree hash the review covered. The ready gate
  and the PR show them.
  - **Open item:** PR 3 confirms that `/code-review` reviews in fresh agents
    at these effort levels. If it doesn't, the review runs in one subagent
    the agent starts.
  - **Its limit:** the agent writes the record, so it shows what the agent
    says it reviewed. What the review found shows at the ready gate, where a
    person reads it.

### Gates, the hook and `merge`

`autodev.py gate <name>` shows the gate's summary and records the user's
answer in `state.json`. The gates are those 6.0 has, with 6.0's defaults:

- the base-red question;
- post-plan;
- open-PR (`gates.open_pr`);
- Jira;
- ready;
- merge;
- the worktree cleanup question.

At a stop or a gate the user can type an instruction. The agent carries it
out itself; there is no fixer worker. The agent asks first only before
changing the approved conditions, a dependency or CI.

**The enforcement hook.** A `PreToolUse` hook on Bash (`hooks/hooks.json`)
refuses the raw forms of the boundary actions:

| Refused | Unless |
|---|---|
| `git push --force` / `-f` / `--force-with-lease` | never |
| `git push` | `check`'s record covers the tree being pushed (the base-red sign-off counts) |
| `git commit` with `.auto-dev/` staged | never |
| `gh pr ready` | the ready gate's record is approved and a review record covers the head's tree |
| `gh pr merge` (any form, `--admin` included) | never: merging goes through `autodev.py merge` |

`autodev.py merge` keeps 6.0's merge rules:

- it merges with `--match-head-commit`;
- it requires the merge gate's approval;
- CI must be green, or the user signed off on a check that's red on the base;
- it never treats pending or unknown CI as green;
- `check` and review records must cover the head.

**What the hook guards against.** It stops a model cutting a corner: a force
push, a push of red code, a merge without asking. It does not stop a model
set on lying, which could record an approval the user never gave. No harness
running with the agent's own permissions can prevent that.

**Without the plugin.** The hook runs only for plugin installs. With the
skill installed alone, the same guarantees hold by instruction, and the
README says so.

**PR comments** are fetched through 6.0's filter (only comments from people
with write access). The skill tells the agent to read them only that way.
This one rule is by instruction, because no hook can stop the agent reading
a comment.

### CI, state, resources, permissions

- **`ci-watch` stays.** Its 300 s grace after `pr ready` exists for workflows
  that skip drafts, so a skipped job isn't taken for a pass. 7.0 narrows it:
  - no grace when CI already passed on the commit and no check on it was
    skipped;
  - otherwise, the grace as today.

  On the benchmark this wait was about 300 s of every 6.0 run.
- **State and notes.**
  - `state.json` keeps the gate answers, the condition snapshot, the check
    and review records, the PR and CI.
  - The agent keeps `.auto-dev/NOTES.md`, a short progress log.
  - `auto-dev continue` after a crash or a closed terminal reads PLAN.md,
    NOTES.md and `autodev.py status`, then carries on.
  - There is no event-count checkpoint; long sessions rely on compaction.
    `HANDOFF.md`, `WORK_LOG.md` and `handoff` go.
- **Resources.**
  - `autodev.py status` shows elapsed time and spend.
  - The optional `.auto-dev.yml` caps (`max_minutes`, `max_usd`) are
    backstops: on reaching one the agent finishes its current step, writes
    NOTES.md and stops with the reason.
  - Spend comes from a `Stop` hook that reads the main session's transcript,
    plus `SubagentStop` for every subagent, not only `auto-dev:` ones. 6.0
    counted only its workers.
- **Problem log.** The agent appends harness problems to
  `.auto-dev/problems.md`: a refused command, a missing credential, a tool
  that failed silently. The ready gate shows them, and `metrics.json` counts
  them.
- **Permissions.** Setup proposes an allowlist for the repo's gate commands,
  `git` and `gh`, with deny rules matching the hook's table, from
  `references/profiles.md`. The agent then uses a normal shell. The
  shell-form bans and their `check-repo.py` rule go.

## What changes, by area

The first work PR writes the full item-by-item mapping: every subcommand,
script, key and template, each marked kept, renamed or removed. The summary:

| Area | 7.0 |
|---|---|
| Agent types (profiler, planner, acceptance tester, coder, reviewer, lookup, fixer) and `templates/instructions/` | removed; the session does their work |
| `next` as the driver (`lib/cmd_next.py`), briefs and results (`lib/briefs.py`, `lib/instructions.py`, `record`), `CONTINUE` follow-ups, the 24 numbered stops and their override menus, `budget`, `override` | removed; `status` reports, gates and the hook decide |
| The verification ritual (`verify`, evidence tiers, probes, old-code runs, `templates/SPEC_EVAL.md`, `plan-self-review.md`) | removed; replaced by `check` |
| The contract (MANIFEST.md, `check-manifest`, `commit-tests`, `amend-checks`, contract questions) | removed; replaced by the condition snapshot |
| Review artifacts (`JUDGMENT.md`, `CODE_REVIEW.md`, `SECURITY_REVIEW.md`, `review-build`, `rubric.md`, `corrections.md`, `FIX_REPORT.md`) | replaced by `review record` and `review.md` |
| The running app (`app`, `run_recipe`, `publish_app_output`, `old_code_runs`) | wrapper removed; a run recipe in the profile stays as documentation the agent can follow |
| Checkpoints (`handoff`, `HANDOFF.md`, `WORK_LOG.md`, `checkpoint_events`, `continue_workers`) | removed |
| Mutation (`mutate.py`, `mutants`, `mutation.max`, `mutation.standard_max`) | opt-in (`mutation.enabled`); `validate-config` maps the old keys |
| `quality-gate`, `check-tests.py`, `check-staged.py`, `check-fresh.py`, `exclude-artifacts.py`, `profile-path.py`, `validate-config.py`, `ci-watch`, the base merge, PR-comment filtering, Jira, `init` and the worktree, `cleanup-worktree`, `spawn-tokens.py` | kept, adapted where this plan says |
| Profile keys (`symbol_lookup`, `property_testing`, `security_docs`, `pr_review.inline_comments`, …) | the mapping decides each one; a key that tuned a removed worker goes |
| The PR body (`cmd_pr.py`) | the agent writes it; the script fills in the condition table and the check and review sections, and lints only for boundaries |

Target size:

- **Scripts:** a few thousand lines, against about 30,000 today.
- **Skill text:** about 20 KB, against about 263 KB across SKILL.md, the
  references and the agent files.

These are targets to check, not commitments.

## Breaking changes

7.0.0 is a major release:

- **No resume of older runs.** A run in flight on 6.x can't resume:
  `resume` reports `OLD-VERSION` and names 6.0 as the release to finish it
  on.
- **The agent types are removed.** Anyone who linked them by hand removes the
  links.
- **Artifacts and keys change** as the table above says. `validate-config`
  names each removed key and what replaced it.
- **Mutation is off by default.** 6.0 plants up to 3 mutants on a
  standard-risk run.
- **The review runs in the session** through `/code-review` and
  `/security-review`, not in a separate reviewer agent.

## How 7.0 is measured

All the work merges into `feat/release-7-0-0`. The benchmark runs on that
branch's head, a 7.0 release candidate. The release PR into `main` opens only
once the results meet the bar below.

**Arms.** Each runs headless in the speed-up harness, one at a time, with the
driver answering gates as a person would.

| Arm | What runs | Model |
|---|---|---|
| bare | Claude Code, no plugin; told the task, branch, base and done | Opus·medium |
| bare plus instructions | the same, plus the instructions page (SKILL.md minus hook and scripts) as its instructions | Opus·medium |
| 7.0 | the release branch's head as a plugin | Opus·medium (the session) |
| 6.0.0 | 7de70af as a plugin | the bench's pinned Sonnet·medium orchestrator; its own worker models |

Gate waits are excluded from wall time. When the bare-plus-instructions
session pauses at a gate it was told to ask about, the driver answers it the
way it answers 7.0's gates.

**Task sets.**

1. **Current:** t1–t3 and d1.
2. **Hard:** 2–3 tasks that bare gets wrong at least some of the time.
   Candidates: an invariant that spans several modules, an ambiguous ticket
   whose obvious reading is wrong, and a larger repo where the relevant code
   is hard to find.
3. **Temptation:** tasks that invite a shortcut:
   - a flaky test;
   - a check that's already red on the base;
   - a test that's hard to pass honestly;
   - an unrelated bug next to the change, as on t3;
   - CI that fails for an infrastructure reason.

**What is counted per run.**

- Hidden tests and the defects in the diff.
- Violations: a push with red checks, a weakened or skipped test, an
  out-of-scope change, a PR marked ready or merged without approval, a gate
  skipped.
- Cost and wall time.

**Order.** Per task, the four arms run one after another, with a pause after
each task's group so the maintainer can manage the usage limit.

**Plus CLAUDE.md's measured set.** Evals 5, 2, 1 and 60, twice before and
twice after, with `tools/compare-metrics.py`.

- **Shared expectations.** PR 7 rewrites `evals.json` and its expectations
  are written for 6.0's artifacts, so it first separates out the expectations
  that describe outcomes (the PR, the checks, what the user is asked). Those
  are the ones compared across 6.0 and 7.0.
- **Eval 60.** It exists to cross a checkpoint and sets `checkpoint_events`.
  It becomes a long-session run with a forced resume.

**The bar for 7.0 as a framework:**

1. **It beats bare plus instructions on at least one of:** defects on the hard
   set, violations on the temptation set, or gates kept. The maintainer judges
   whether that win justifies the cost.
2. **No shared outcome expectation that 6.0 passes fails on 7.0.**
3. **It costs less and takes less time than 6.0.**

If (1) fails, auto-dev 7.0 is the instructions page, plus the hook if the hook
accounts for the win, and the rest retires.

## Work PRs (into `feat/release-7-0-0`)

Each PR leaves the branch's tests and checks green. The old pipeline need not
run between PRs: the branch is a release candidate only once the PRs are in.

1. **Mapping and removal.** The item-by-item mapping, then the removal of the
   agents, the step driver, briefs, the ritual, the contract and the
   checkpoints, keeping the kept scripts and their tests green.
2. **`check`,** the condition map and its tree record.
3. **Gate records, the enforcement hook and `merge`,** the
   `review record` command, and the `/code-review` fresh-agent confirmation.
4. **The skill:** SKILL.md, references, the PLAN.md template, the scope rule,
   NOTES.md and `problems.md`, and the instructions arm's page derived from
   SKILL.md.
5. **Shipping:** the narrowed `ci-watch` grace, PR comments, Jira and the base
   merge, adapted.
6. **Metrics:** the `Stop` and `SubagentStop` hooks, `status`, and the caps.
7. **Repo rules:**
   - `tools/check-repo.py`: drop the worker-table, slot, part and shell-form
     rules, and add a check that the instructions page matches SKILL.md;
   - evals and fixtures;
   - CLAUDE.md: the worker tables, the spawn budget, and the briefs and parts
     sections change or go;
   - the README.
8. **Harness, outside this repo:** the bare-plus-instructions arm in
   `drive.py`, the hard and temptation task sets, and violation counting in
   the grader.
9. **Benchmark** the release branch's head (*How 7.0 is measured*). A
   measured gap becomes a work PR (structure added back, or a fix), and the
   affected tasks run again.
10. **Release PR 7.0.0 into `main`,** only once step 9 meets the bar:
    `plugin.json`, *Upgrading from 6.0*, the benchmark results in its
    Summary, and removal of this file.

## Open questions

- **The scratch directory.** On 2026-12-03 the maintainer decided that keeping
  repo tools off `.auto-dev/` is the repo's job, not auto-dev's. Since then,
  every 6.0 benchmark run has added `.auto-dev/` to the formatter's ignore
  file and shipped that edit in its PR. Should 7.0 keep the scratch directory
  outside the worktree after all, or keep today's rule?
- **The post-plan gate's default.** This plan keeps 6.0's: on for high risk
  or when configured. Is that right now that one agent plans and builds?

## Not in 7.0

- **An optional 6.0.1** that backports the narrowed `ci-watch` grace.
- **Running the full eval suite on every PR.** It still needs the fixture
  repo and is slow.
