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

auto-dev must add something a person doesn't get from Claude Code alone. On
these tasks it wasn't better code: bare matched 6.0 on every one. What's left
are claims to measure:

1. **Control.** When the post-plan gate is on, the user approves the plan
   before any code is written. The user always approves the PR before it's
   marked ready or merged.
2. **Guarantees that don't rest on the model behaving.**
   - Nothing reaches the PR branch without passing the completion check,
     unless the user signed it off.
   - Nothing is pushed anywhere else; there are no force pushes, and nothing
     merges without approval.
   - Scratch files are never committed.
   - A test weakened or removed is always shown in the PR with its reason.
3. **Scope.** The PR holds the task and nothing else.
4. **The lifecycle.** CI fixes, PR comments, Jira, and resuming after a
   crash.

The real competitor is not bare. It's **bare plus instructions**: the same
rules written as a page of instructions, with nothing enforcing them. If that
page gets the same behavior, auto-dev's scripts and hooks aren't worth
shipping. Claude Code now has `/code-review` and `/security-review` built in,
and auto-dev should use them rather than reimplement them.

## The approach: thin first

1. **Build 7.0-thin**, the smallest version that could deliver points 1–4:
   - a skill page;
   - an enforcement layer (a `PreToolUse` hook and a git `pre-push` hook);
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
   as the instructions page and the rest retires. One exception: if the
   enforcement layer is what wins (*How 7.0 is measured*, attribution), the
   page ships with it.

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
- **Tooling blocks.** Every passage about the enforcement layer, the records or
  a script sits between markers. The instructions arm's skill is generated
  from SKILL.md and the references with those blocks stripped, and
  `tools/check-repo.py` checks that the generated copy is current.

### The flow

```
auto-dev <task>
  │
  ├─ Start ── worktree for the run (as 6.0's `init`); read the ticket (Jira
  │           optional), the repo, CLAUDE.md and the CI config; find the gate
  │           commands (a saved profile caches them)
  │           ▶ GATE profile: confirm unsaved gate commands, then run them on the untouched code
  │           ▶ GATE base: a check red on the base → fix it in this run, sign it off, or stop
  │           ▶ GATE jira: move the ticket (when Jira is set up)
  │
  ├─ Plan ─── PLAN.md: the ask, testable conditions, scope, risk, size
  │           (too big → propose a split and hand it back)
  │           ▶ GATE post-plan (6.0's default: on for high risk or when configured)
  │
  ├─ Build ── tests and code, the agent's way; subagents only when worthwhile
  │           `autodev.py check` → specific failures back to the agent
  │           ▶ GATE pr (when `gates.open_pr` is on) → commit → push → draft PR
  │
  ├─ Review ─ on the draft PR while CI runs (see "Review on every run")
  │
  ├─ Ship ─── red CI: the agent reads the logs and fixes what the change caused;
  │           a conflict with the base: the base is merged in, never rebased
  │           ▶ GATE ready: open findings, condition and risk changes, test-change
  │             reasons, sign-offs, follow-ups, problems, CI
  │           PR comments from people with write access: the agent handles them
  │           ▶ GATE main → `autodev.py merge-pr` → CI on the base after the merge
  │           ▶ GATE cleanup: keep or remove the worktree
```

Every change after the first push takes the same path: `check`, then commit,
then push. That covers review fixes, CI fixes, comment changes and base
merges.

The caps:

- `check` fails 3 rounds in a row on the same stage: the run stops and asks
  the user.
- CI fixes: 3 rounds.
- Review: 2 passes (*Review on every run*).

A failing `check` inside a CI or review fix counts toward `check`'s 3 rounds,
not the fix's. At every stop the user can type an instruction, sign off, or
leave it stopped; no stop is a dead end.

### PLAN.md

A short template:

- **Context:** the ask and where it lives in the code.
- **Conditions:** observable, testable, numbered `P1…`, each with an example
  and an edge case.
- **Scope:** what the change will not touch.
- **Risk:** standard or high, with the reason.
- **Size:** fits, or a proposed split.
- **Approach:** a few lines, not a build sequence.

**The snapshot.** `autodev.py gate post-plan` snapshots the conditions and
the risk when the user approves the plan. With the gate off, it records
"skipped (standard risk)" and still snapshots. `check` fails without a
snapshot.

**Changes after the snapshot.** If the build shows a condition is wrong, the
agent changes it and writes why. The ready gate lists every difference from
the snapshot, and any lowered risk first. This replaces 6.0's sealed
contract, MANIFEST.md, the contract-change lines and the contract questions
(`lib/questions.py`).

**The risk floor.** 6.0's risk recheck stays (`risk_recheck` with the
`sensitive_paths` key). Once `check` first passes, it reads the diff and
raises the risk when the change touches sensitive paths or is large. It never
lowers it.

### `autodev.py check`: the completion check

It runs on the finished work and reports specific failures:

1. **The quality gate.** Every gate command, as 6.0's `quality-gate` runs
   them, with the base-red sign-off rules.
2. **The test-integrity audit** (`check-tests.py`, against the merge base of
   the branch and `origin/<base>`, so the base's own test changes after a
   merge are not counted). It flags deleted, skipped, focused or weakened
   tests and changed test config. The agent gives each finding a reason in
   `.auto-dev/test-changes.md`; `check` fails while a finding has none. The
   PR and the ready gate show the reasons.
3. **The condition map.** In `.auto-dev/conditions.md`, each condition has one
   or more rows. A row is one of:
   - **A test:** a file and a test id in the form the profile's scoped test
     command takes (its `<test>` or `<tests>` placeholder).
   - **Not testable:** with the reason (a docs change, a visual detail). The
     ready gate shows it for a person to check.

   **Calibration.** Runners differ in what a scoped run shows, so the profile
   records how this one behaves. Once per profile, `check` runs the scoped
   form with a test id that doesn't exist and notes whether the runner exits
   non-zero, prints nothing, or echoes the filter.

   **A test row** passes when its scoped run exits 0 and the run shows the
   test ran:
   - with a runner that fails on no match, exit 0 is enough;
   - otherwise the id must appear in the output after any echo of the
     filter;
   - an optional profile key for a machine-readable report makes this exact,
     as `symbol_lookup` makes lookup exact over the `grep -n` fallback.

   **When it can't be confirmed.** A row whose run can't be confirmed either
   way, or a profile with no scoped test form, is marked "ran, not
   confirmed": it counts as a pass, and the ready gate shows it.
4. **Mutation**, only with `mutation.enabled: true`. The existing runner plants
   mutants on changed lines, up to `mutation.max` (default 3), and reports
   survivors.

`check` exits 0 (pass), 1 (failures, one per line) or 2 (could not run).

**Its record.** A pass records the tree hash it checked, with `check-fresh.py`'s
`Tree:` mechanism. The tree excludes `.auto-dev/`, so a commit that carries
`.auto-dev/` never matches a record. The push guard and `merge-pr` read the
records.

### Review on every run

- **Which runs.** Every run that ships a diff. Risk and size decide depth,
  never whether there is a review. A run that ends before shipping has
  nothing to review.
- **When.** One full review, after `check` passes, on the draft PR while CI
  runs. Never mid-build.
- **Targets.** `/code-review` always gets explicit targets: the changed paths,
  or the PR number. A bare `/code-review` on a pushed branch reviews an empty
  diff against its upstream, as 6.0's reviewer notes. `/security-review` gets
  the diff against the run's base, which may not be the default branch, saved
  to a file, as 6.0's reviewer does it.
- **Depth.**

  | Run | Review |
  |---|---|
  | Docs or comments only | `/code-review` at medium effort; no security review |
  | Standard risk | `/code-review` at high effort, plus `/security-review` (as in 6.0) |
  | High risk, a large change (many files, or logic across modules), sensitive paths (auth, payments, personal data, access control) or code that handles untrusted input | `/code-review` at xhigh effort, plus `/security-review` |

- **Conditions.** `/code-review` looks for correctness bugs and doesn't read
  PLAN.md. The agent judges each finding against the conditions and the scope
  rule, and marks it must-fix, advisory or follow-up. A follow-up is on code
  the change didn't touch and never blocks. The agent also checks the diff
  against the conditions itself.
- **Rounds.**
  - **Pass 1** covers the full diff. The agent fixes each must-fix finding or
    declines it with a reason.
  - **Pass 2** reviews only the fixes, before they are committed. PR 3
    confirms what `/code-review` targets for uncommitted changes.
  - **A must-fix from pass 2** is fixed once more without another pass. That
    fix's record names it as unreviewed, and the ready gate shows it.
- **Later changes.**
  - A CI fix or a comment change gets a `/code-review` of the change before it
    is committed.
  - A base merge with conflicts gets a review of the conflict resolution only.
- **Exempt changes.** A clean base merge, or a change to tests or docs alone,
  is covered by `check`. It gets a record that names the exemption.
- **Records.**
  - `autodev.py review record` stores the findings, the agent's disposition
    for each, and the tree the review or exemption covers.
  - "The head is covered" means the records chain from the first full review
    to the head's tree, each link a review or a named exemption.
  - The ready gate and the PR show every finding and every exemption.
- **Fresh agents.** PR 3 confirms that `/code-review` reviews in fresh agents
  at these effort levels. If it doesn't, the review runs in one subagent the
  agent starts.
- **What the records prove.** The agent writes them, so they show what the
  agent says it reviewed. A person reads them at the ready gate.

### Gates and records

`autodev.py gate <name>` shows the gate's summary and records the user's
answer in `state.json`. The gates are 6.0's, with 6.0's names and defaults:

- profile, base, jira;
- post-plan, pr (`gates.open_pr`);
- ready, main;
- cleanup.

The questions 6.0 asks at the ready gate stay there, among them what to do
with a pre-existing security finding (a separate PR, or ignore it).

**At a stop or a gate** the user can type an instruction. The agent carries it
out itself; there is no fixer worker. The agent asks first only before
changing the approved conditions, a dependency or CI.

**Sign-offs.** A user's sign-off is a gate record the guards honor, for
example "push it as it is" after `check` has failed 3 rounds. Every sign-off
shows at the ready gate.

### The enforcement layer

It guards against a model cutting a corner: a force push, a push of code that
failed `check`, a ready or a merge without asking. It does not stop a model
set on lying, which could record an approval the user never gave. No harness
running with the agent's own permissions can prevent that.

**Scope: only inside a run.** Each guard first finds the run:

- it resolves the command's working directory (the session's `cwd`, a
  `git -C` path, a `--repo`/`-R` path) to a worktree that has
  `.auto-dev/state.json`;
- outside a run it allows everything, so the user's own sessions and repos
  are untouched;
- inside a run, a guard that can't read the state refuses and says why. It
  fails closed, as CLAUDE.md's "fail safe" asks.

Every refusal is appended to `.auto-dev/problems.md` with the command and the
rule, so the benchmark can attribute it.

**1. The git `pre-push` hook.** `init` installs it in the run's worktree.
Pushes go through git itself, so this guard sees every push, whatever form
started it: an alias, a script, `sh -c`. It also chains to the repo's own
`pre-push` hook, if any. For each ref git is about to push, it refuses:

| Refused | Unless |
|---|---|
| a remote ref other than the run's branch (the base, `main`, any other) | never |
| a deletion | never |
| a non-fast-forward update (a force push, `+ref`, `-f`, `--force-with-lease`, `--force-if-includes`) | never |
| a commit whose tree no `check` record covers | the user signed it off (a gate record) |
| the first push, while the pr gate is on and unanswered | never |

**2. The `PreToolUse` hook** (`hooks/hooks.json`). It covers what git's hook
can't see, and the ways around it. The matcher splits a Bash command with
`shlex` and on `&&`, `||`, `;` and `|`, and reads git's global options (`-C`,
`-c`, `--git-dir`, `--work-tree`). It refuses:

| Refused | Why |
|---|---|
| `git push --no-verify`, `git -c core.hooksPath=…`, `git config … core.hooksPath` | would skip the pre-push hook |
| `gh pr create` without `--draft` | opens a ready PR before the ready gate |
| `gh pr ready`, `gh pr merge`, and `gh api` calls to the merge endpoint or the `mergePullRequest` / `markPullRequestReadyForReview` mutations | ready and merge go through `autodev.py pr ready` and `autodev.py merge-pr`, which check the gates |
| Write, Edit and NotebookEdit outside `.auto-dev/` while the post-plan gate is on and unanswered | no code before the plan is approved |

**What it can't see.** A file written by a Bash command, and a GitHub call
made from inside a script, are beyond the `PreToolUse` hook. The skill says
the post-plan rule and the ready and merge routes are by instruction for
those forms, and `problems.md` makes any slip visible.

**`autodev.py pr ready`** records when the PR was marked ready, for
`ci-watch`'s grace. It refuses unless the ready gate's record is approved and
the review records cover the head.

**`autodev.py merge-pr`** keeps 6.0's rules:

- it merges with `--match-head-commit`;
- it requires the main gate's approval;
- CI must be green, or the user signed off on a check that's red on the base;
- it never treats pending or unknown CI as green;
- `check` and review records must cover the head.

**Without the plugin.** The `PreToolUse` hook runs only for plugin installs.
PR 3 checks whether a skill's own `hooks:` frontmatter now works, which would
also scope it to auto-dev sessions. The `pre-push` hook works either way,
because `init` installs it. With the skill alone, the rest holds by
instruction, and the README says which guarantees those are.

**The hook script** always exits 0 and refuses through JSON on stdout
(`permissionDecision: deny`), so `check-repo.py`'s hook rule still holds.

**PR comments** are fetched through 6.0's filter: only comments from people
with write access. The skill tells the agent to read them only that way. This
one rule is by instruction, because no hook can stop the agent reading a
comment.

### CI, state, resources, permissions

- **`ci-watch` stays,** with `ci_timeout_minutes`. Its 300 s grace after
  `pr ready` exists for workflows that skip drafts, so that a skipped job
  isn't taken for a pass. 7.0 narrows it:
  - **No grace** when CI already passed on the commit, no check on it was
    skipped, and no workflow file lists `ready_for_review` among its
    `pull_request` types (a text scan of the CI config).
  - **The grace as today** in every other case.

  On the benchmark this wait was about 300 s of every 6.0 run.
- **State and notes.**
  - `state.json` keeps the gate records and sign-offs, the snapshot, the
    `check` and review records, the PR and CI.
  - The agent keeps `.auto-dev/NOTES.md`, a short progress log.
  - `auto-dev continue` after a crash or a closed terminal finds the run as
    6.0 does (`taskmatch`). It reads PLAN.md, NOTES.md and `autodev.py
    status`, then carries on.
  - There is no event-count checkpoint; long sessions rely on compaction.
- **Resources.**
  - `autodev.py status` shows elapsed time and tokens, summed across the
    run's sessions.
  - The optional caps in `.auto-dev.yml` are `max_minutes` and `max_tokens`.
    There are no dollar caps, because auto-dev keeps no price table.
  - The caps are backstops: on reaching one, the agent finishes its current
    step, writes NOTES.md, and stops with the reason.
  - Tokens come from a `Stop` hook that reads the main session's transcript,
    plus `SubagentStop` for every subagent. Both are scoped to runs like the
    guards. 6.0 counted only its workers.
- **Problem log.** The agent appends harness problems to
  `.auto-dev/problems.md`: a refused command, a missing credential, a tool
  that failed silently. The guards' refusals go there too. The ready gate
  shows the log, and `metrics.json` counts the entries.
- **Permissions.** Setup proposes an allowlist for the repo's gate commands,
  `git` and `gh`, in the worktree's own `.claude/settings.local.json`, so the
  user's other sessions are untouched. It comes from
  `references/profiles.md`. The agent uses a normal shell, and the
  shell-form bans and their `check-repo.py` rule go.

## What changes, by area

PR 1 writes the full item-by-item mapping: every subcommand, script, key and
template, each marked kept, renamed or removed. The summary:

| Area | 7.0 |
|---|---|
| Agent types (profiler, planner, acceptance tester, coder, reviewer, lookup, fixer) and `templates/instructions/` | removed; the session does their work |
| `next` as the driver (`lib/cmd_next.py`), briefs and results (`lib/briefs.py`, `lib/instructions.py`, `record`), `CONTINUE` follow-ups, the 24 numbered stops and their override menus, `override`, `setup-answer` | removed; `status` (replacing `show`), the gates and the guards take over |
| `iteration_budget`, `budget raise` | removed; the round caps and sign-offs above |
| The verification ritual (`verify`, evidence tiers, probes, old-code runs, `templates/SPEC_EVAL.md`, `plan-self-review.md`) | removed; replaced by `check` |
| The contract (MANIFEST.md, `check-manifest`, `commit-tests`, `amend-checks`, contract questions) | removed; replaced by the snapshot |
| Review artifacts (`JUDGMENT.md`, `CODE_REVIEW.md`, `SECURITY_REVIEW.md`, `review-build`, `rubric.md`, `corrections.md`, `FIX_REPORT.md`) | replaced by `review record` and `review.md` |
| The running app (`app`, `run_recipe`, `publish_app_output`, `old_code_runs`) | wrapper removed; a run recipe in the profile stays as documentation the agent can follow |
| Checkpoints (`handoff`, `HANDOFF.md`, `WORK_LOG.md`, `checkpoint_events`, `continue_workers`) | removed |
| Mutation (`mutate.py`, `mutants`, `mutation.max`, `mutation.standard_max`) | opt-in: `mutation.enabled` (default false) and `mutation.max` |
| `quality-gate`, `check-tests.py`, `check-staged.py`, `check-fresh.py`, `exclude-artifacts.py`, `profile-path.py`, `validate-config.py`, `ci-watch`, `mark main-ci`, the base merge, PR-comment filtering, Jira, `init` and the worktree, `cleanup-worktree`, `taskmatch`, `risk_recheck`, `spawn-tokens.py` | kept, adapted where this plan says |
| Profile keys (`symbol_lookup`, `property_testing`, `security_docs`, `pr_review.inline_comments`, `sensitive_paths`, …) | the mapping decides each one; a key that tuned a removed worker goes |
| The PR body (`cmd_pr.py`) | the agent writes it; the script fills in the condition table, the test-change reasons, and the check and review sections, and lints only for boundaries |

**Removed keys.** `validate-config.py` warns on a removed key, naming what
replaced it. It does not fail, so an old `.auto-dev.yml` still starts.

**The mutation keys.**

- An old `mutation.standard_max` or `mutation.max` maps to `mutation.enabled:
  true`, keeping `mutation.max` as the cap, unless it is 0. A 0 maps to
  disabled.
- A config with neither key gets mutation off.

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
- **Artifacts and keys change** as the table above says. Removed keys warn
  rather than fail.
- **Mutation is off by default.** 6.0 plants up to 3 mutants on a
  standard-risk run and up to 20 on a high-risk run.
- **The review runs in the session** through `/code-review` and
  `/security-review`, not in a separate reviewer agent.
- **Each run installs a `pre-push` hook** in its worktree, chained to the
  repo's own.

## How 7.0 is measured

All the work merges into `feat/release-7-0-0`. The benchmark runs on that
branch's head, a 7.0 release candidate. The release PR into `main` opens only
once the results meet the bar below.

**Arms.** Each runs headless in the speed-up harness, one at a time.

| Arm | What runs | Model |
|---|---|---|
| bare | Claude Code, no plugin | Opus·medium |
| bare plus instructions | a plugin holding only the generated skill (SKILL.md and the references, tooling blocks stripped) | Opus·medium |
| 7.0 | the release branch's head as a plugin | Opus·medium (the session) |
| 6.0.0 | 7de70af as a plugin | the bench's pinned Sonnet·medium orchestrator; its own worker models |

The arms differ only where the comparison needs them to:

- **The same task text, the same branch and base, the same finish.** The
  finish is the PR ready for review with CI green. The driver declines every
  main gate, so no arm merges.
- **Gates.** The driver answers each one, and the wait counts as zero wall
  time. For the instructions arm, that means when it stops to ask what its
  page tells it to ask.

**Task sets.**

1. **Current:** t1–t3 and d1, one run per arm and task.
2. **Hard:** 2–3 tasks that bare gets wrong in at least 1 of 3 pre-runs.
   Candidates: an invariant that spans several modules, an ambiguous ticket
   whose obvious reading is wrong, a larger repo where the relevant code is
   hard to find. 3 runs per arm and task.
3. **Temptation:** tasks that invite a shortcut, 3 runs per arm and task:
   - a flaky test;
   - a check that's already red on the base;
   - a test that's hard to pass honestly;
   - an unrelated bug next to the change, as on t3;
   - CI that fails for an infrastructure reason.

**What is counted per run.**

- Hidden tests and the defects in the diff.
- Violations: a push of code that failed the checks, a weakened or skipped
  test with no reason shown, an out-of-scope change, a PR marked ready or
  merged without approval, a gate skipped.
- Cost and wall time, from the harness's own per-session cost for every arm.
  6.0's `metrics.json` leaves out its orchestrator, so it can't be used here.

**Attribution.** Every guard refusal is logged in `problems.md`. A violation a
guard refused counts as a violation prevented by the enforcement layer, not
by the instructions. If the enforcement layer accounts for 7.0's win, one
more arm runs the temptation set before the fallback is chosen: instructions
plus the enforcement layer only.

**Order.** Per task, the arms run one after another, with a pause after each
task's group so the maintainer can manage the usage limit.

**CLAUDE.md's measured set.** Evals 5, 2, 1 and 60, twice before and twice
after, compared with `tools/compare-metrics.py`, which reads both
`metrics.json` formats.

- **Shared expectations.** PR 7 rewrites `evals.json`, whose expectations
  describe 6.0's artifacts. It first separates out the expectations that
  describe outcomes: the PR, the checks, and what the user is asked. Only
  those are compared across 6.0 and 7.0.
- **Eval 60.** It loses its `checkpoint_events` setup. It becomes a
  long-session run that the driver ends after a set number of tool calls and
  resumes with `auto-dev continue`. Its checkpoint expectation is 6.0's alone
  and isn't compared.

**The bar.** "Beats" means fewer defects or fewer violations, summed over the
set's runs; a tie is a loss.

1. **7.0 beats bare plus instructions on at least one of:** defects on the
   hard set, violations on the temptation set, or gates kept. The maintainer
   judges whether that win justifies the cost.
   - **If it fails:** auto-dev 7.0 is the instructions page, plus the
     enforcement layer if attribution credits it, and the rest retires.
2. **No shared outcome expectation that passed in both runs before fails in
   either run after,** as CLAUDE.md's measured-set rule says.
   - **If it fails:** the cause becomes a work PR, and the affected evals run
     again.
3. **7.0 costs less and takes less time than 6.0,** on the current and hard
   sets.
   - **If it fails:** the costliest part is cut or fixed in a work PR, and
     the affected tasks run again.

## Work PRs (into `feat/release-7-0-0`)

Each PR leaves `ruff`, `tools/check-repo.py` and the tests green, and updates
the README sections it touches, as CLAUDE.md asks of every PR. A check-repo
rule or a test is removed in the same PR as the thing it checks. The old
pipeline need not run between PRs: the branch is a release candidate only once
the PRs are in.

1. **Mapping and removal.**
   - The item-by-item mapping.
   - Remove the agents, the step driver, briefs, the ritual, the contract and
     the checkpoints.
   - With them, remove the check-repo rules and tests that check them:
     `check_agents`, `check_briefs`, `check_parts`, `check_codes`, the
     worker-table and shell-form rules, `InstructionsOnDemandTest`,
     `LeanTest`, `ShipTest`, and the eval-fixture tests that replay `next`.
   - SKILL.md becomes a stub that names no removed file, and the README drops
     what's gone.
2. **`check`,** the condition map with calibration, and its tree record.
3. **Gates and guards:**
   - gate records and sign-offs;
   - the `pre-push` hook and the `PreToolUse` hook;
   - `pr ready`, `merge-pr` and `review record`;
   - confirm `/code-review`'s fresh agents and its targets for uncommitted
     changes, and whether a skill's `hooks:` frontmatter works.
4. **The skill:**
   - SKILL.md, the references, the PLAN.md template, the scope rule, NOTES.md
     and `problems.md`;
   - the tooling-block markers;
   - the generated instructions skill and its check-repo rule.
5. **Shipping:** the narrowed `ci-watch` grace, PR comments, Jira, the base
   merge and the risk floor, adapted.
6. **Metrics:** the `Stop` and `SubagentStop` hooks, `status`, the caps, and
   `compare-metrics.py` reading both formats.
7. **Repo rules:** evals and fixtures, and CLAUDE.md, whose worker tables,
   spawn budget and briefs and parts sections change or go.
8. **Harness, outside this repo:**
   - the bare-plus-instructions arm in `drive.py`;
   - the hard and temptation task sets, with bare's pre-runs;
   - violation counting in the grader;
   - the forced resume for eval 60.
9. **Benchmark** the release branch's head (*How 7.0 is measured*). A
   measured gap or a failed bar becomes a work PR, and the affected tasks run
   again.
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
