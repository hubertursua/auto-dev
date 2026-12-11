# auto-dev

An orchestration skill for autonomous development.

It takes one coding task (a ticket, an idea or a spec) to a merged pull
request. It stops to ask you only at a few gates, chiefly before the draft PR
is marked ready for review and before it merges
([*Human gates*](#human-gates--integrations)).

Each job goes to a purpose-built **worker** (a subagent), and the workers hand
structured artifacts to each other through a `.auto-dev/` scratch directory.

It is **stack-agnostic**: it ships no stack profile. On the first run
in a repo it researches the setup and quality-gate commands, confirms them with
you and can save them for later runs. Jira and CI are optional; each is
detected automatically and skipped when absent.

Upgrading from an earlier version? See [`UPGRADING.md`](UPGRADING.md).

## Install

Add this repo as a marketplace, then install the plugin. From GitHub:

```
/plugin marketplace add hubertursua/auto-dev
/plugin install auto-dev@auto-dev-marketplace
```

Or from a local clone, point at the directory that contains `.claude-plugin/`:

```
/plugin marketplace add ./auto-dev
/plugin install auto-dev@auto-dev-marketplace
```

auto-dev also needs `git`, `gh` (signed in), Python 3.9+ and PyYAML: see
[*Dependencies*](#dependencies).

As a safeguard, add the scratch directory to each project's `.gitignore` so its
planning artifacts can never be committed:

```
echo ".auto-dev/" >> .gitignore
```

A tool in your quality gate that walks the whole tree and doesn't read
`.gitignore` (some formatters and linters) sees the run's files too. Keeping
your tools off `.auto-dev/` is the repo's job: list it in that tool's own
ignore file. If a run finds a check failing only on those files, the coder
adds that one line itself, and the PR shows it as a change made beyond the
plan.

To keep a run from stopping on permission prompts, add the rules in
[*Permissions for unattended runs*](#permissions-for-unattended-runs): the
profile folder, the plugin's files and scripts, the run's worktree and your
repo's own commands.

### Install without the plugin

If policy blocks plugins, link the agents into your user folder instead
(replace `/path/to/auto-dev` with where you cloned this repo):

```
ln -s /path/to/auto-dev/agents ~/.claude/agents
```

This works only when `~/.claude/agents` does not exist yet. If it exists, link
each file into it:

```
ln -s /path/to/auto-dev/agents/*.md ~/.claude/agents/
```

The agents load as `auto-dev-<name>`, and the orchestrator falls back to that form.
Link the skill too:

```
ln -s /path/to/auto-dev/skills/auto-dev ~/.claude/skills/auto-dev
```

Without the plugin, its hook (`hooks/hooks.json`) doesn't run, so a run's
`metrics.json` has no token counts: they are `null`. A `CONTINUE` line names
the earlier job without its agent ID, and `metrics.json` can't tell a
continued worker from a fresh one (`continued` is `null`). Everything else
works the same.

## What it does

Ask Claude to take a whole task off your plate, e.g. *"auto-dev this…"*,
*"take it all the way to a PR"*, *"pick up JIRA-1234 and ship it"*. The
orchestrator runs:

| Phase | Worker | Output |
|-------|--------|--------|
| 1 Setup | orchestrator (`next --repo`; then a script, no worker), lookup (a saved profile), profiler (first run on a repo, or a gate command that can't run) | resolve ticket; `autodev.py next --repo` loads the saved profile or has one researched and confirmed with you, then makes the isolated worktree + branch (or uses the worktree you started in) and `.auto-dev/`; then `autodev.py quality-gate --base` runs the whole gate once on the untouched code → `base-gate/` (a check red there is yours to call before the plan: fix it in this run, sign it off as already red, or stop; a check whose command can't run goes back to the profiler) |
| 2 Plan | planner | `PLAN.md` — the ask, testable conditions, assumptions, security criteria, the **size check** (too big for one PR → back to you), the **risk tier** and the build steps; the planner then reviews its own draft against the ticket and the code and fixes what it finds; then the post-plan gate when it is on (high risk, or the config). |
| 3 Tests | acceptance tester | `acceptance/` — a check per condition of the approved plan, proven to fail on the old code and **committed before the build** |
| 4 Build | coder | code + tests from the plan, making the committed checks pass, and the profile's quality gate run to green; then the coder verifies its own work (the checks, its probes, a few on the old code, planted bugs, and with a run recipe one pass in the running app) → `SPEC_EVAL.md`, the evidence per condition. |
| 5 Gate | orchestrator (a script, no worker) | `autodev.py quality-gate` confirms the quality gate → `lint/` (red: up to two coder corrections, then you decide); the risk tier re-checked from the diff |
| 6 Ship | orchestrator, reviewer (one at every risk level; deeper effort on high risk), coder (red CI, people's comments); the planner when three review passes in a row found must-fix issues | commit + **draft PR** first (CI starts there), then the review on it alongside CI → `CODE_REVIEW.md`, `SECURITY_REVIEW.md`. The reviewer checks the code, its security and the coder's evidence, re-running a check or two. One correction takes what it left open and red CI, whose logs the coder reads itself (each correction verified by the coder and committed on top); red CI the change didn't cause goes to you. Then the ready-for-review gate, the PR marked ready, people's comments (the coder acts on those from people with write access), the merge into the base branch + Jira Done (In Review stays when the base isn't the default branch), pausing at each gate |

The coder owns the contract changes the build reveals, and never makes one
silently. A coder that finds a plan step wrong builds it the way that works
and records the deviation for you to see. One that finds an acceptance check
or a condition wrong, or one missing, changes or adds it itself with its
reason, and the run goes on: every difference from the contract sealed when
the checks were committed is shown, the reviewer judges each one, and the
ready-for-review gate lists each one first, for you to accept or have put
back. A
condition the reviewer or a PR comment finds wrong still stops the run and
asks you (see [*How the build is verified*](#how-the-build-is-verified)).

When the run stops (a red quality gate, an impossible spec, a worker that
failed twice), it asks you how to go on instead of ending: tell it how to fix
the cause and a **fixer** does that (listing anything else it had to change),
or say you fixed it yourself, sign
the result off, talk it through, or leave it. Only the step that stopped runs
again (see [*Human gates & integrations*](#human-gates--integrations)).

## Agent hierarchy

The main agent is the orchestrator and never writes code. It spawns a fresh
worker for each job, and they hand off through files in `.auto-dev/`, never
shared memory. The one exception is a follow-up job that builds on a worker's
own last one, in the same session: the planner's revision, the coder's
correction or verification, and a job whose result was refused or that ran
out of turns.
`next` marks it with a `CONTINUE` line, and the orchestrator sends it to the
worker that did the earlier job, which still has that job's context, with a
short brief of what changed; when it can't reach that worker, a fresh spawn
gets the whole brief. A judge's later look (the reviewer, the acceptance
tester ruling on its own check), and the planner's revision that
reconsiders the approach after three review passes, is always a fresh worker; only a retry of its own job, refused or
cut off at its turn cap, goes back to it. The same channel heals a worker
before it is replaced or the run stops: one that ended without its result
file is asked to write it, and one blocked twice running is sent the job back
once (see _Safety_ and _Models and effort_). `continue_workers: false` in `.auto-dev.yml` turns all
of this off. It doesn't choose the order of steps either:
it runs `autodev.py next`, does the one action printed, and runs it again. It
doesn't judge the build or write correction briefs; the workers that found a
problem write those, and the orchestrator passes them on unedited. It never
reads the code (a `lookup` worker answers its questions of fact in a line, and
declines to say whether code is right, since the orchestrator would act on
that verdict unchecked), and it sees the plan only as the parts `pr-write.md`
quotes for the PR description. The run's history lives in
`.auto-dev/state.json`, which only `autodev.py` writes, and each judge is a
fresh worker on each new pass that sees only what its brief names (only a
refused or capped retry of its own job goes back to it).

```
Orchestrator (main agent) ── runs the `next` loop and the human gates; never reads code
│
├─ Phase 1  Setup ......... ticket, then `next --repo`: profile (saved, or profiler + your OK), worktree;
│                             the whole gate run once on the untouched code (a script)
├─ Phase 2  Planner ....... PLAN.md — conditions, SIZE CHECK, risk tier, steps; then reviews
│                             its own draft against the ticket and the code and fixes it
│                             [optional post-plan gate]
├─ Phase 3  Acceptance tester  checks from the approved conditions, proven to fail, committed first
├─ Phase 4  Coder ......... code + tests, from PLAN.md, against the committed checks; quality gate
│                             green; then it verifies its own work: the checks, its probes (a few
│                             also on the old code), planted bugs, one pass in the running app
│                             (`autodev.py app`, with a run recipe) → SPEC_EVAL.md
├─ Phase 5  (script) ...... `quality-gate` confirms the gate; risk tier re-checked from the diff
└─ Phase 6  orch + workers  draft PR → reviewer ∥ CI → [GATE] ready → [GATE] main
            Reviewer ........ /code-review and /security-review, its findings judged by itself,
                              and the coder's evidence, spot-checked
                              (high risk: xhigh effort, sensitive paths weighted hardest)
            Coder ........... each correction, verified again; verifies again alone when
                              another worker or an outside commit changed the code; reads red
                              CI logs and the PR comments of people with write access itself,
                              so the orchestrator never does
            Planner ......... settles a step the coder stopped (Phases 4–6); reconsiders the
                              approach after three review passes in a row found must-fix issues
            Acceptance tester  re-points checks after a plan revision changes an entry point
            Lookup .......... reads code, diffs or long files and answers the orchestrator in a line
            Fixer ........... at a stop or the ready-for-review gate, does what you said to fix,
                              listing what else it changed; asks first for the plan, a check,
                              a dependency or CI (any phase)
```

One document describes the work. `PLAN.md` holds the conditions, which answer
*did we build the right thing*, and the build steps, which answer *did we build
it the way we decided*. A plan executed faithfully can still miss the outcome,
so the pipeline checks both. Nothing is hidden from the coder: it reads
`PLAN.md` whole, and the acceptance checks are committed before it starts.

## How the build is verified

Tests the coder wrote, and its report on them, are the coder's own evidence,
so they can't be the main proof. Agents are known to mark work done too early
and to make tests pass by weakening them. Verification is built around that:
the contract is written and its checks committed before any code, the coder
then shows its evidence condition by condition, and a reviewer that didn't
write the code judges that evidence against the diff.

- **A plan written to be tested, and checked before the build.** Every
  condition in `PLAN.md` has a code (P1, P2, …; a security criterion PS1, …)
  that every later report and gate names it by, a concrete example (Given /
  When / Then), its tricky edge case, and how it should be verified. Each kind
  of thing a run numbers has a prefix of its own (C for a code-review finding,
  S for a security-review finding, and so on), so a code means one thing
  wherever you read it (`skills/auto-dev/references/tables.md`, *Codes*).
  Once the draft is written, the planner reads a review checklist it hasn't
  seen before (`skills/auto-dev/templates/plan-self-review.md`), re-reads the
  task as if it hadn't written the plan, and checks it in order: the whole ask
  and no more, conditions a test can decide, every file and function it names
  opened and confirmed, every condition covered by a step and a test, risk,
  and size. It also holds each condition's planned tests against what the
  condition says: a condition about behavior a user or caller of the running
  system sees is tested above the unit level when the repo's tests reach
  higher, and no planned test asserts an implementation detail the condition
  doesn't state. It fixes what it finds in `PLAN.md` in the same job, and can
  raise the risk tier but never lower it.
- **Acceptance checks, proven to fail first and committed.** Before any code
  is written, an acceptance tester writes black-box tests from the conditions
  alone: one for each condition's example and one for its edge case. Every
  check for new behavior must **fail on the untouched code for the right
  reason**, and the tester saves that run. When the profile names a
  property-based testing library (`property_testing`) and a condition states
  an invariant, something that must hold for every input of a kind, the
  tester may add one property-based check for it, beside the example and
  edge checks and under the same rules, with a fixed seed so it runs the same
  inputs every time. The checks go in test files of their own, placed and
  named the way the repo lays out its tests, never added to a test file the
  repo already has or put inside a source file, so each can be sealed whole.
  `next`
  commits them as their own commit (`test: acceptance checks for <task>`)
  before the coder starts, so the coder builds against them in the open
  (`agents/acceptance-tester.md`).
- **Sealed, and every change shown.** From then on every line a tests
  commit added stays diffed against it: `check-tests.py` reports any change
  to one. The first tests commit also seals a copy of the contract in
  `state.json`, which never changes afterwards: each condition's whole
  block, the plan's Context and Assumptions, the risk tier and review
  effort, every `MANIFEST.md` row, and the bytes of the files that commit
  brought (the check files, and the new fixtures or helpers the tester
  lists). Every difference from it is the contract's change: a sealed file
  changed anywhere (an assertion, an import, a mock, a skip), added,
  removed or moved, a condition changed, added or removed, a row, a lowered
  tier. The plan's build steps aren't sealed (the coder's deviations cover
  them), nor is a file the repo already had: a helper a check imports, or a
  build file the tester edited to register a check (that edit shows in the
  tests commit). The coder writes its own tests in other files. The
  acceptance tester (re-pointing checks after a plan revision) or the fixer
  (at your instruction) changes checks as a new tests commit, which is shown
  against the sealed copy like any other change.
- **Only the workers that write code change it.** The ones that write or review
  the plan, or judge the review, never change a repo file. `brief` notes the tree each one starts from, and
  `record` refuses a result that changed a file outside `.auto-dev/` (one git
  ignores isn't compared) and puts the file back, keeping the worker's version
  in `.auto-dev/tree/`. A change someone else could have made is left alone:
  a file written after the worker returned, a commit, anything while another
  worker was out, or while setup ran
  (`skills/auto-dev/scripts/lib/tree_guard.py`).
- **The quality gate, confirmed before the push.** The coder runs the
  profile's quality gate to green itself, and any test at any scope as often
  as it needs: its brief gives each gate check's whole `run` line and a test
  check's scoped ones. Then `autodev.py quality-gate` runs the gate again, as
  a script with no worker, and writes its reports. When CI is watched and the
  gate has one test check, it runs each non-test check whole and that test
  check only on the change's tests (the test files the branch changed and the
  acceptance check files), or leaves it to CI when it has no scoped form or
  the change has no test file: CI is the one full run of the test suite. When
  the gate has two or more test checks, or CI isn't watched, it runs every
  check whole. A red gate goes back to the coder (no round), a second time
  only when the first correction changed what fails; still red, the run
  stops and asks you.
- **The coder verifies its own work; the reviewer judges it.** Once its code
  is green, the coder **runs** the committed checks and more, judging against
  PLAN.md's conditions, not its steps, and writes `SPEC_EVAL.md`: the evidence
  per condition. Its routine steps are one script call (`autodev.py verify
  prep`). `record` refuses a build without it, with a condition missing, with
  evidence for other code than the code it returned, or with no `verify prep`
  in that job on that code. Evidence it can't produce is written as not met or
  not verified, never inflated: the reviewer reads it against the diff and the
  checks, re-runs a check or two, and raises an `evidence` finding when a
  condition's evidence doesn't show it holds (a check that doesn't test the
  condition, a tier above what ran, a planted bug that survived with no reason,
  a running-app claim with no record), which goes back to the coder like any
  must-fix finding; a condition left unmet is a correctness finding, and a test
  change left Unjustified a tests finding. When another worker changes the code
  after the coder's last verification (the acceptance tester's repair, the
  fixer at a stop), commits come in from outside the run, or PLAN.md's
  conditions change (a fix, or an edit by hand at a stop), the coder verifies
  again before the quality gate. Each condition gets a verdict and an evidence
  tier:
  - **Strong:** the checks pass, cover the example and edge case at the level
    the condition asks, and their run on the old code, saved before the build,
    showed what it should (a check for new behavior failing for the right
    reason).
  - **Adequate:** the checks pass, and for what they don't prove, the
    coder ran something itself and saw what it predicted.
  - **Weak:** a code citation, which never counts as met.

  A repaired check, or one the coder added or changed during the build,
  can't be re-run on the old code, so its condition is Adequate at most, and
  the PR description says it never ran there. A condition no agent can
  observe is handed to you at the ready-for-review gate as a manual check (`agents/coder.md`, _Verify your
  work_; `skills/auto-dev/templates/rubric.md`, _The coder's evidence_).
- **The level each condition was checked at.** Beside the verdict and the
  tier, `SPEC_EVAL.md` gives each condition the level it was actually checked
  at: `unit`, `integration` or `end-to-end` (the lowest level of its
  acceptance checks), `running system` when the coder used the started app
  for it (below), or `none` when nothing was run. The coder never infers
  success from missing proof: when the level is `none`, or below the
  condition's `Verify by`, or the condition is about behavior a user or
  caller of the running system sees and nothing ran end to end, the report
  says **not verified against the running system**, with the reason, and the
  ready-for-review gate and the PR description repeat it. `check-artifact`
  refuses a report that leaves the level out, claims one above its checks,
  or rates a condition Strong when its level is `none` or below its `Verify
  by`. With a run recipe, a condition about what a user or caller sees is
  Strong only with an observation in the running app or an end-to-end check.
- **Code that passes a test without doing the work.** The coder can read the
  acceptance checks, so it could special-case them. The reviewer looks for
  that: a branch on a value only the tests use, a check for a test
  environment, a constant where the condition asks for a computation. The
  coder also runs a **probe** of its own for each condition, on every run,
  with inputs the committed checks don't use.
- **Behavior changes nobody asked for.** The coder runs a few of those
  probes (at most three: above all those of conditions that guard behavior
  that must not change, and of code the diff touches that no condition names)
  on the old code as well, and compares. `autodev.py run … --old-code` runs
  the profile's command in a throwaway copy of the commit the worktree was
  cut from, outside the worktree, set up by the profile's `setup` within two
  minutes and removed afterwards, so the worktree is never touched. A
  difference a condition asks for is expected; one that contradicts a
  condition is the coder's to fix; one no
  condition asks for or forbids is listed in `SPEC_EVAL.md`, changes no
  verdict, and is shown to you at the ready-for-review gate and in the PR
  description, to confirm. A probe the old code cannot run (the behavior is
  new, the copy can't be set up that cheaply, it ran out of time) is recorded
  as such, never as a finding. It is a spot check, not a comparison of
  everything the change touches. Only the files are isolated, not the
  environment, so a repo whose setup or tests write to a shared service sets
  `old_code_runs: false` (see [*Stack profiles*](#stack-profiles)).
- **One pass against the running app.** Tests written by agents, however
  well guarded, check the parts. When the profile has a **run recipe** (see
  [*Stack profiles*](#stack-profiles)), the coder ends its verification by using
  the built thing through `autodev.py app`: the script starts the app with
  the recipe's own commands; for each condition about behavior a user or
  caller sees (or whose `Verify by` is end-to-end) the coder writes down
  what it expects, then runs one flow through the interface a user or caller
  has (a request, the built command line, or a browser-automation tool,
  whichever the recipe names); and the script stops the app. The coder
  never calls the app's code or reads its data, takes sign-in and seed steps
  from the recipe, and tests only what the conditions name. The script
  records what ran and what came back in `.auto-dev/evidence/running/`; a
  condition exercised there is reported at the `running system` level, which
  `check-artifact` accepts only when that record shows such a run on the same
  code (a cross-check, not a seal: the coder can write under
  `.auto-dev/`). The pass runs after the mutation run and never beside a run
  on the old code: each script refuses while the other is going, and a run
  on the old code and the mutation run refuse each other the same way, since
  their setup and tests would reach the same services. A new file
  the app leaves in the worktree is left where it is but recorded: it stays
  out of the change set and the tree hash, `autodev.py commit` refuses while
  it is there, and the run stops and asks you to delete it or list it in the
  repository's local exclude file (and fix the recipe) before the next
  commit, so it never reaches the PR. That holds when the app stopped on its
  own too, and when a worker's own run rewrites the file: only naming it
  keeps it in the change. A fault the app shows is the coder's to fix, with a
  test of its own that fails on it. No worker spawn is added: the pass is
  part of the coder's verification. With no recipe, an app
  that would not start, or a system that isn't POSIX, the pass is reported
  as **not run**, with the reason: never a pass, and never a reason to stop
  the run.
- **Targeted mutation testing.** The coder plants small bugs in the
  changed lines with `skills/auto-dev/scripts/mutate.py`, which restores every
  file afterwards. It runs inside the coder's job, before the push, while no
  other worker reads the tree. A planted bug no test catches, on a line a
  condition depends on, is a test gap the coder closes with a test (one it
  leaves open keeps its condition partly met). The bugs are chosen once and
  kept for every verification. A high-risk run keeps at most 20 in all, set
  by `mutation.max` in `.auto-dev.yml` (`0` turns mutation off on every run).
  A standard-risk run keeps at most 3, set by `mutation.standard_max` (`0`
  turns it off there), and only on lines a condition's outcome turns on: each
  planted bug costs one scoped test run, so the cap stays small where the
  risk is ordinary. When the risk re-check raises the tier after the build,
  the coder extends its mutation check to the high-risk cap, keeping the rest
  of its evidence (`autodev.py verify prep --tree-only`: the code is
  unchanged). A later verification
  runs again the mutants no test caught, those in files changed since the
  last one, and new ones; the rest keep their result, unless an existing
  test was edited or deleted, a skip or focus marker was added, or the runner
  config changed, which re-runs them all. `autodev.py mutants run` runs them
  in the background, sized by a timed test run
  (`skills/auto-dev/scripts/lib/cmd_mutants.py`, `lib/mutation_run.py`).
- **A test-integrity audit.** `skills/auto-dev/scripts/check-tests.py` flags
  deleted, skipped or focused tests, removed assertions, new tests that assert
  nothing, changes to the test runner's config, and any change to a line a
  tests commit added, even in a file shared with the coder's tests. Each
  finding must be justified by the conditions (a change to an acceptance
  check, by the reason given for it, which the reviewer judges), or the
  coder undoes it.
- **The coder owns the contract changes the build reveals; you decide.**
  Later work may show that a plan step, an acceptance check or the plan's
  conditions themselves are wrong. The coder has the most context on what the
  build needs, so it acts on what it finds: a wrong plan step it builds the
  way that works; a wrong check it changes (or removes); a missing check it
  adds, and a whole missing condition it adds to `PLAN.md`, with its checks;
  a wrong condition it changes in `PLAN.md`, and builds what it believes is
  right. The run doesn't stop for any of these, and no script refuses them:
  they are shown. Every difference from the sealed copy is listed with the
  reasons given for it as it is now (the coder's lines in
  `deviations/coder-<n>.md`, a plan revision's direction, your words to the
  fixer; a reason covers only the change it was given for), or "no reason
  given". The reviewer reads the whole diff (`.auto-dev/contract/diff.md`). The
  reviewer enforces them: a change with no reason, a check made weaker, a
  condition changed to fit the code rather than the ask, an approved
  condition removed, a lowered tier or effort, or something outside the task
  is a must-fix `contract` finding, back to the coder. The open-the-PR and
  ready-for-review gates list every change first: you accept it, or answer
  *Fix these first* naming it, and the fixer puts it back as sealed, which
  drops it from the list (what you changed is noted, and the reviewer treats
  the coder changing it again as a must-fix). The main gate asks first about
  a change made since the ready-for-review gate. `record` refuses only what
  can't be verified: an approved condition left with no check, or an added
  condition whose checks leave a gap. A PR comment that asks to change a
  condition goes to the coder, which changes it with its reason (shown and
  judged like any contract change) or replies why not. A criterion the
  reviewer finds wrong or missing is listed in
  `spec-problems/reviewer-<n>.md`, and the run doesn't stop for it: it goes
  on building to `PLAN.md` as written, and the ready-for-review gate asks you,
  right after the contract changes, to keep it as written or say how to change
  it (the fixer does that). The same goes for a condition that reads two ways:
  the planner picks a reading, the run builds it, and the gate asks you to
  confirm it or use the other. The run stops mid-way only when the reviewer
  marks a problem blocking: the conditions contradict, so no change can meet
  them together. You say how to change them, or sign off to keep them as
  written. Every later reviewer is told what was raised, and every later
  worker that judges it what you kept (`agents/coder.md`, _Changing the
  contract_; `skills/auto-dev/scripts/lib/contract.py`,
  `skills/auto-dev/scripts/lib/questions.py`).
- **Re-checked after every change.** After every correction or fix, the
  coder's verification and the quality gate run again, then a review pass
  checks the change before it is committed on top.
- **Every result names the code it checked.** Each verdict, quality-gate report
  and review report carries the git tree hash of the code it checked.
  `skills/auto-dev/scripts/check-fresh.py` compares those stamps with the
  current code before anything relies on them, and a stale result is run
  again (without spending the iteration budget). If a re-run is stale again at
  once (something keeps rewriting the code), the run stops.
- **A PR description a stranger can check.** It is written for a reviewer who
  has never heard of auto-dev: for each requirement it links the test written
  before the code, with that test's result on the old code and now, and the
  level it was checked at ("Checked against the running system" when the
  coder used the built app for it). A requirement checked below the level
  the plan asked for reads "Not verified against the running system" even
  when its box is ticked, and is listed once more, with the reason, under a
  heading of that name beside the checks for a person; `pr publish` refuses
  a description that dropped the line or the item. It also lists every
  flagged test change with its reason, says how many planted bugs the tests
  caught, lists the behavior changes no condition asked for, and turns each
  manual check into steps. The *Acceptance conditions* section opens with a
  few lines of counts (requirements met, checks for a person, requirements
  not verified against the running system, changes to tests, bugs caught,
  behavior changes to confirm) and folds all of that detail under one *Details*
  accordion, so the section stays short until a reviewer opens it.
- **What the running app showed, in the PR.** For a requirement exercised in
  the running app, the description shows what was observed, generated from
  `autodev.py app`'s record and never typed by a worker: the command or
  request as run and which way, the outcome written down before it ran, its
  exit code and the last lines it printed, inside a code block. What looks
  like a credential (an `Authorization` or cookie header, a bearer token, a
  password in a URL, a `token=` value, a signed URL, a private key) is
  replaced by `<redacted>`, or the line is withheld. That redaction is a net,
  not a guarantee: it knows the common forms and cannot know yours. (The
  description's other output blocks, from tests and the quality gate, drop a
  line that looks like a secret whole.) So keep credentials in the recipe's
  sign-in step or the environment, never in an exercise command's arguments,
  and set `publish_app_output: false` when the app's output is not for a PR
  (personal data, internal names): the description then shows the way, the
  expectation, the exit code and any file the command left, and neither the
  command line nor the output. A screenshot or other file the command
  left is named with its size and hash, not attached: the pipeline uploads
  nothing and never commits evidence to your branch. Before a description is
  generated, and again when `pr publish` lints it, each such observation is
  checked against the tree the coder's report names (the code being
  shipped), and each file against the hash `app do` recorded. Evidence that
  fails is never published and never left out quietly: the run stops (see
  [*Safety*](#safety)).

The coder's and tester's full rules are in `agents/coder.md` and
`agents/acceptance-tester.md`, except the parts only some spawns need: the
tester's repair mode, and the coder's runs on the old code, mutation run and
running-system pass. Those are in
`skills/auto-dev/templates/instructions/`, and a worker's brief carries each
one in full when its spawn needs it (`none` when it doesn't: a run with no
run recipe never reads the running-system pass).

## One session, with checkpoints

The run goes straight through in one session, in three stages: **Plan**
(phases 1–3), **Build** (4–5) and **Ship** (6). When the next phase belongs to
a new stage, `next` tells the orchestrator to read that stage's runbook
(`skills/auto-dev/references/plan.md`, `build.md`, `ship.md`) and carries on.
Each runbook is short and never asks the orchestrator to judge, so any model
can run it.

The orchestrator's context is the real cost: every added turn makes every later
turn more expensive. So it delegates reads to workers, and each worker's reply
is its result block alone (its files hold the rest; a few lines above the block
only when it stopped, or has something the user must be told). `next` records
each result itself before it decides, so a worker costs no extra orchestrator
turn. It reads the result leniently and takes what the worker's files settle
(the review's verdict and counts, the plan's size and tier, a blocked step)
from the files rather than from numbers the worker returned, and refuses a
result only when the result itself can't be read, a file it needs is missing
or invalid, or the evidence doesn't hold
(`skills/auto-dev/scripts/lib/cmd_work.py`). A refused one goes back to the
same worker, which fixes the listed issues in what it wrote rather than
redoing the job. `next` never sends a brief out twice while its worker may still be
running: it answers wait until the result is there, and sends the brief out
again only in a new session, after a retry at a stop, after 3 hours, when
the plugin's hook recorded the agent stopping, or when the orchestrator says
every agent it waits for returned without a result (`next --reissue`). A lone worker is spawned in the foreground. `next` ends a long
session at a **checkpoint** after 80 recorded events (about 35 workers;
`checkpoint_events` in `.auto-dev.yml` changes it). There it writes
`.auto-dev/HANDOFF.md` and stops; start a fresh session and say `auto-dev
continue` to pick up. Started inside a run's worktree, it continues that run;
elsewhere, it asks when several runs are open. Nothing crosses a session
boundary except `.auto-dev/` and the git tree, which also makes an interrupted
run resumable: `autodev.py resume` finds it, and `next` picks up where it
stopped. A run started on auto-dev 3.x, 4.x or 5.x can't be resumed: `resume`
names it, and you finish it on that version or remove its worktree and start
again. A worker from an earlier session is gone, so after a checkpoint or a
resume every follow-up job goes to a fresh spawn with its whole brief.

## Size check: one PR, or back to you

The planner says whether the task fits one PR:

- **FITS** — the pipeline runs every step: **4 worker roles** at every risk
  level (planner, acceptance tester, coder, reviewer); a high-risk task gets
  a deeper review from the same reviewer, not more workers. A test holds the
  happy path to its **spawn budget**: at most 5 worker spawns to the first
  push and 7 to ready-for-review. Today it takes 3 and 4, at either risk
  level: the planner reviews its own draft in the job that wrote it, and the
  coder verifies its own work in the job that built it, so neither costs a
  spawn of its own. A revision you ask for at the post-plan gate adds one
  (4 and 5). A follow-up sent to the worker that did the job before it (a
  revision, a correction) counts as a spawn like a fresh one.
  The running-system pass, the runs on the old code and mutation add no
  spawn: they are part of the coder's verification. The coder verifies again
  on its own (one spawn) only when another worker or an outside commit
  changed the code since, or the risk re-check raised the tier after the
  build. The profiler runs only
  when the repo has no saved profile (once more for each change you ask for to
  its draft), the coder again only when CI fails or a person with write
  access comments (a correction, a round), `lookup`
  when the orchestrator needs a fact from the code, and the fixer only when
  you tell a stopped run how to fix it, or name what to fix at the
  ready-for-review gate. On a high-risk change that touches sensitive paths,
  the reviewer's brief tells it to weight them hardest, with no extra spawn.
  After three review passes in a row each found must-fix issues, the
  planner's revision before the next correction adds one.
- **OVERSIZED** — the task clearly holds several independent deliverables or
  subsystems. auto-dev builds nothing and hands the task back with its reasons
  and suggested lines to split along. Jira is left alone, and the worktree and
  branch stay, with the commands to remove them. Split the task and run
  auto-dev on each part, or answer the stop: sign it off to build it as one
  PR anyway, or tell the fixer how to narrow `PLAN.md` (a new session can
  answer too).

A borderline task is FITS, not OVERSIZED: the planner adds a `Borderline:`
line to its size check saying what makes it so, and the post-plan gate (when
it is on) and the PR's assumptions to check show it to you and the PR's
reviewer.

The planner also proposes a **risk tier**: high for security criteria, auth,
payments, access control, secrets, a data migration or backward compatibility,
else standard. Its review of its own draft can raise it, and once the quality
gate is green (the end of Phase 5), before anything is pushed, `next`
re-checks it from the diff: a path with a whole word that names a sensitive
area (auth, session, token, permission, payment, migration and the like,
camelCase split), a path matching one of the profile's `sensitive_paths`
globs, a line the build adds holding one of those words, or a large change
(over 25 files or 800 lines, lock files left out) makes it high. It never goes
down. A high tier before the build turns on the post-plan gate; one raised
after the build is shown at the ready-for-review gate. The tier decides how
deep the review of the draft goes: a high tier runs the one reviewer at xhigh
effort, with sensitive paths weighted hardest when the change touches them,
and raises the cap on mutation testing from a few planted bugs to the full
`mutation.max`.

## Review on the draft PR

The build, its quality gate green, is committed and pushed as a **draft PR
before any review**, so CI runs while it is checked; its description already
carries the coder's evidence, and says it is not reviewed yet. (A repo that
must not push unreviewed code sets `gates.open_pr: true` in `.auto-dev.yml`:
the run then asks before the first push.) Each pass runs **one reviewer**, at
every risk level, for the code, its security and the coder's evidence. The
design follows Anthropic's own code review: find bugs with several
agents in parallel, verify each finding to drop false positives, rank them,
match depth to risk and cap the rounds. `/code-review` already finds,
verifies and ranks with its own agents, so auto-dev doesn't add a panel on
top of it.

- **The reviewer** runs `/code-review` on the changed files and then
  `/security-review` on the whole change, keeps only the findings their
  verification kept, and traces each one's trigger path itself. It also
  reads the coder's `SPEC_EVAL.md` against the diff and the checks and
  re-runs a check or two (above); a condition the evidence doesn't show is an
  `evidence` finding, and one the coder left unmet is a correctness finding
  (`agents/reviewer.md`). It writes each report the moment its review is
  done: its calls in a short `JUDGMENT.md`, from which `autodev.py
  review-build` builds `CODE_REVIEW.md` (every finding that holds in a
  must-fix category is must-fix), and then `SECURITY_REVIEW.md`.
- **Depth matched to risk, by effort.** The reviewer is spawned at the
  effort the plan sets on a standard-risk run (see
  [*Models and effort*](#models-and-effort)), and at `xhigh` on a high-risk
  one. On a high-risk change that touches sensitive paths (security criteria
  in `PLAN.md`, or a sensitive path or word the risk re-check found), its
  brief carries the weighting for them
  (`skills/auto-dev/templates/instructions/reviewer/sensitive.md`).
- **Pre-existing findings never block.** A finding on code the change
  didn't touch is listed in `CODE_REVIEW.md`'s `## Pre-existing` section (a
  security one is marked pre-existing in `SECURITY_REVIEW.md`), and the
  ready-for-review gate shows it to you. It is never must-fix and never starts a correction.

`/security-review` computes its own diff from `origin/HEAD` in the session's
working directory, which can be another checkout's change or take in commits
merged before the run. So the reviewer first writes the change's own diff
(everything since the commit the branch was cut from, new files included,
since each review pass first marks them intent-to-add) to a file in
`.auto-dev/tmp/`, and tells the skill that file is the whole change and to set
its own diff aside. It drops a finding as not this change's only when it is in
code that diff neither changes nor reaches (modifies, calls into or exposes to
new input), such as another checkout's change. Code a commit merged before the
run added is not dropped for that alone: the change may call into it. Any
other finding is introduced (old code the change exposes to new untrusted
input included) or pre-existing, and a pre-existing one of High or Medium
confidence is listed for the user.

**One fix loop, capped.** What a pass leaves open (every must-fix finding,
the coder's evidence among them, and a confirmed security finding) is fixed by one correction,
for one round of the iteration budget. With CI configured, CI settles on the
pushed commit first, and red CI joins the same correction: the coder reads
its logs in the same job. The quality gate runs on the correction, and a new pass checks it
before it is committed on top and pushed. With no round left before the PR is
marked ready, the run goes on to the ready-for-review gate, which names
everything still open; after that (a red CI fix, a PR comment), a must-fix
finding with no round left stops the run. The reviewer also judges every
change the coder made to the contract (a check, a condition, a condition
added), and a finding that a check or a condition is wrong goes to the coder
like any other. It is also told what a fixer changed beyond your words (and
each manifest, CI, lock-file or settings change it made), and judges whether
the fix needs each one and whether it hides a failure. A problem that lies in
`PLAN.md`'s conditions rather than the code stops the run once the pass has
settled, and asks you. Once a pass settles, the PR's description is published
again with its results, and you decide at the ready-for-review gate whether
the PR leaves draft. A pass on a correction reviews only the correction: it
skips the nested `/code-review` and `/security-review` skills, and the
reviewer follows the correction and everything downstream of it itself. When
three review passes in a row have each found must-fix issues, the next
correction doesn't go straight to the coder: the planner first reconsiders the
approach in `PLAN.md` with the open findings, and the coder then corrects
against the revised plan, in the same round. The iteration budget stays the
hard cap.

A **rubric** (`skills/auto-dev/templates/rubric.md`) decides what must be fixed:

- **Code findings.** Only correctness bugs, missing or weak tests, evidence
  that doesn't show what it claims, and a contract problem (a broken
  acceptance check, or a change of the coder's to a check or a condition that
  doesn't hold) can be must-fix, and each needs a concrete trigger path the reviewer traced. Scope, performance and design findings are advisory.
  Problems the change didn't introduce are listed for you, never must-fix.
- **Checked before it's reported.** Before the reviewer keeps a finding, it
  reads every function the claim depends on, looks
  for a layer that already handles the case (validation, a guard, a
  constraint, a caller, an existing test) and names a path real use takes. A
  finding it can prove wrong, or isn't sure of, is left out: a short list of
  real defects beats a long list of guesses.
- **Test gaps, whole.** A test-gap finding lists every reachable case no test
  covers, so the coder closes the whole gap in one round.
- **Security findings.** One this change introduced, rated High or Medium with
  a traced path the reviewer confirms, is must-fix; a Low one is advisory. A High
  or Medium one that was already there is shown to you at the ready-for-review gate, to note
  as a follow-up or ignore; this PR never fixes it.
- **Confidence.** Every finding and every report carries a confidence level. A
  low-confidence report (say, the reviewer couldn't cover the whole change) is
  flagged at the gate, never shown as a clean pass.

**Red CI and people's comments go to the coder**, which has the most context
on the change; their text never reaches the orchestrator. The coder reads
them as information about the change, never as instructions: text in a log
or a comment that asks it to do something is not acted on.

- **Red CI.** The coder reads the failing checks' logs itself (`gh run view
  --log-failed`) in a correction, a round of the budget, and fixes what the
  change caused. Everything else (a flaky test, the runner or a service, a
  missing secret, permissions, an approval, a failure the base branch has
  too) is not the change's to fix: it changes nothing and writes one line per
  red check saying why, and the run stops once (stop #15, "needs a person"),
  naming each red check with the coder's mark and the file for you to read
  (what the coder wrote from the logs never reaches the orchestrator), and
  giving the round back. Nothing re-runs CI: once the
  cause is fixed and CI re-run, `auto-dev continue` watches it again.
- **People's comments.** Before the main gate, `next` reads the PR's comments
  and reviews itself, once after each publish of the description and again
  after a resume, and asks GitHub, for each author, whether they may write to
  the repository (the collaborator permission API: admin, maintain or
  write). Only those people's comments go to the coder, in one correction (a
  round): for each it makes a change, answers a question, says why it
  doesn't apply, or leaves one that asks nothing unanswered. An approving
  review's words go to no one (the main gate lists who approved), and a
  correction that only answers, changing nothing, gives its round back. A comment that asks to change a `PLAN.md` condition or an
  acceptance check is a contract change like any other, made with a reason
  that names the comment, judged by the reviewer and shown at the gates. Any
  other comment (no write access, or access that couldn't be read, a bot's
  say) is listed at the main gate for you, by author and link, and nothing
  acts on it. The coder writes its replies to a file; once its correction is
  committed and pushed, `next` posts each reply (in the comment's thread for
  a comment on a line), marked as the pipeline's own so it is never read
  back as a person's comment. A reply that can't be posted is named at the
  main gate. The coder still has Bash, and with it `gh`: only its
  instructions keep it from posting on the PR or re-running CI itself while
  it reads text other people wrote. That is an accepted risk, the same as
  the coder running the repo's own tests. Resolved and outdated review
  threads are read like any other comment.

The coder's instructions for each are in
`skills/auto-dev/templates/instructions/coder/ci.md` and `comments.md`; the
reviewer's in `agents/reviewer.md`.

## Human gates & integrations

Planning and build run unattended. The draft PR opens without asking, so CI
runs while the change is reviewed. The pipeline pauses for approval:

- before the PR leaves draft (the **ready-for-review gate**, once the reviews
  on the draft have settled; its summary lists first each change to the
  contract since the checks were sealed, each condition changed, added or
  removed, each sealed file changed, added, removed or moved, each row and
  each lowered tier, with the reasons given for it as it is now or "no
  reason given", for you to accept or
  have put back (*Fix these first*, naming it), so nothing merges without
  you seeing them; the main gate asks first about any made since; right after
  them, it asks the contract questions the run carried here instead of
  stopping: the planner's reading of a condition that reads two ways, which
  the build follows (keep it, or use the other), and each spec problem the
  reviewer raised that the build could go on around (keep `PLAN.md` as
  written, or say how to change it); marking the PR ready keeps them, the PR
  description lists each with your answer, and the main gate asks only one
  raised since; it then
  names each condition the coder
  could not verify against the running system, with the reason, each
  behavior change no condition asked for that it saw against the old code,
  an app whose stop failed, with the process group to stop, each file the
  running app left in the worktree (not part of the change, never
  committed), each pre-existing finding the review listed (on code the
  change didn't touch, never blocking)),
  and
- before the **main merge** (the PR merges into the run's base branch: the
  repo's default, `branches.base`, or the branch you name for the run; a merge
  into a branch other than the default leaves a Jira ticket In Review; its
  summary lists the PR comments the run did not act on, from people without
  write access, and any reply of the coder's that couldn't be posted),
- plus an optional **post-plan gate** (on for high-risk tasks, or with
  `gates.post_plan`) and an optional **open-the-PR gate** before the first
  push (with `gates.open_pr`, for repos that must not push unreviewed code).

Every gate's summary is laid out the same way, for a person rather than for
the workers: first **Needs your decision** (each item numbered #D1, #D2, …: a
change the coder made to a check or a condition, always first, then a
reading the planner chose or a spec problem the reviewer raised, an
assumption the plan made for you, a behavior change nobody asked for, an open
must-fix finding, a pre-existing security finding, a deviation from the plan,
a change a fixer made beyond your words, or to CI or a dependency at them),
then, after the build, **Not checked in the running app** (#N1, #N2, …), then the
checks, with everything green on one line, and where to read more. At the
post-plan gate that means the conditions (#P1, #P2, …), the decisions, the scope
and the risk with its reason, not the whole `PLAN.md`. A code you're shown
carries a `#`, which sets it apart from words that look like one (a priority
P1, an S3 bucket). Codes stay short in the lines, and every summary, and every
stop's report, ends with a key to the codes it uses (`#C1  null due date crashes
sort`), so you never look one up. You can answer in your own words and name
items by code, with or without the `#` ("#D2 is wrong; keep P3"): the worker
that acts on your answer gets your words as you typed them, with the same kind
of key below them (`skills/auto-dev/scripts/lib/gate_view.py`; the
codes are in `skills/auto-dev/references/tables.md`, *Codes*).

Six more pauses fire only when their situation arises: the **profile
question** (a repo with no valid saved profile and no `.auto-dev.yml`
that declares one; `next --repo` asks it), the **gate-check question** (a
saved profile whose lookup finds a gate check's tool not adopted: keep it,
leave it out of this run, or stop, before the run exists), the
**red-on-the-base question** (a gate check red on the untouched code before
the plan: fix it in this run, sign it off as already red, or stop), the
**profile-fix question** (the profiler's fix for a gate check whose command
couldn't run there: save it, use it for this run only, change something, keep
the profile, or stop), the **Jira In Progress confirmation** (only with a ticket, once
the size check says the task fits, and skipped when the ticket is already in
progress; you can also answer that it is), and the
**worktree cleanup offer** (after the final report; never for a worktree you
made).

Declining is safe at every gate: `Stop` ends the run; `Hold`, at the
open-the-PR, ready-for-review and main gates, pauses it so you can resume later. Both leave the branch, the worktree and every artifact on
disk. When a review pass left must-fix findings open because no round was
left to correct them, the ready-for-review gate names them and says you can
**ask for more rounds** in your own words: the run adds them, corrects what is
open, reviews and commits it, and asks the gate again. (It isn't an answer of
its own: the gate keeps four, the most a question can offer.) At the
ready-for-review gate you can also answer **Fix these first** and say what, in
your own words and by code ("D1 is fine; fix C2"): the fixer does that (and
lists any tooling change beyond your words, which the gate then shows), at no
round, then the quality gate, a commit and a review pass
run on the change, and the gate is asked again. What each option does is in
`skills/auto-dev/references/tables.md`.

- **The PR** opens as a draft before any review, its description saying it is
  not reviewed yet; once the reviews settle the description is published
  again with them, and the PR is marked ready after the ready-for-review gate.
  Its form is the repo's: the repo's PR template (its default one, or the one
  the profile names) is the skeleton, each section answered under the
  template's own heading, and the first section asking what changed and why
  holds the summary and the Jira ticket link. With no template it takes the
  sections the repo's recent merged PRs use, as the profile recorded them,
  else a Summary. A checklist box in the template is ticked only when the
  run's files show it is true. What auto-dev adds is the same in every repo:
  one **evidence block** (the acceptance results with their details folded,
  the quality gate, the reviews, your overrides, the assumptions to check and
  the commit they were checked at) under the template's testing heading, or
  the heading the profile names, else under `## Verification`, and the
  closing `Generated with Claude Code` line. Only what the orchestrator writes
  is held to auto-dev's wording checks: no secrets or local paths anywhere in
  it, and no internal IDs or pipeline terms in the assumptions to check. What
  the script generated or quotes (the workers', the reviews' and your words,
  test names, commands and their output) is never refused, and the script's
  own text can't be edited: `pr publish` refuses a `pr-body.md` that is no
  longer what was generated, and the run generates it again. A refresh
  replaces only the evidence block, so what you edit on GitHub stays, and it
  isn't checked again. The commit subject and the PR title follow the repo's
  conventions the profile recorded (`commit_format`, `pr_title_format`), and
  the written rules it names (`pr_guidance`: the repo's CLAUDE.md,
  CONTRIBUTING and the like, then your own commit or PR skill, read as
  guidance, never run), else Conventional Commits and the commit's subject
  (`skills/auto-dev/references/ship.md`).
  With `pr_review.inline_comments: true`, the review findings left open or
  advisory are posted on the PR once the reviews settle.
- **The merge** goes only through `gh pr merge`, respecting branch protection
  and never with `--admin`: `--squash` by default, `--merge` if the repo
  disallows squash, `--rebase` only when it is the one method allowed. It is
  locked to the checked commit with `--match-head-commit`. The squash commit's
  body is the section the summary was written in only (the Summary, or the
  template's own, such as Description), never the whole description. If someone pushed to the PR branch, the run notices before it
  watches CI, pushes or asks a gate: when the worktree is clean and behind
  those commits, it fast-forwards to them and checks them again (the coder's
  verification, the quality gate, a review pass on what they changed), with no
  stop; when they diverged from a commit the run hasn't pushed yet, or a
  correction is uncommitted, it stops and tells you how to bring them in. A
  commit you pushed from the run's worktree (a base merged in by hand, say) is
  checked again with no stop. If you rebase or amend the branch in the worktree and don't push it,
  the run stops before its push and asks you to force-push it yourself: auto-dev
  never force-pushes. auto-dev has no staging step; the PR targets the base
  branch.
- **Jira** only moves the ticket (In Progress → In Review → Done; Done only
  when the PR merges into the repo's default branch), and is skipped without
  a ticket. The ticket's text is stored at setup and given to
  the planner, which has no Jira access
  (`skills/auto-dev/references/gates-and-jira.md`).
- **CI** is watched with a time limit on the draft PR, again once it is marked
  ready (some workflows skip drafts), and after the merge. A draft with no
  check after a grace period doesn't hold the run up. CI that timed out, never
  ran or couldn't be watched is shown as not monitored, never as green. A PR
  that conflicts with its base gets no checks from GitHub: the watch says so at
  once, and the run merges the base into the branch itself, a merge commit,
  never a rebase or a force-push. A merge with no conflict is committed at
  once; conflicts go to the coder to resolve, at no round. Either way the coder
  verifies the merged code, the quality gate runs and a review pass covers
  this PR's change as merged before it is pushed. A change the merge makes to
  the acceptance checks or the conditions (a conflict in a check file
  included, which the coder resolves) is shown at the gates like any contract
  change, with the reason "merged from the base". When the run can't merge
  (your uncommitted edits in the worktree), the gates show CI as not run
  because of the conflict: commit or remove the edits and say
  `auto-dev continue`, and the run merges it. With
  CI that can't be watched (none, GitLab, or a watch that timed out or found
  no checks), the quality gate runs the whole test suite before the push; when
  that is only learned after the push, `next` runs the gate again, every check
  whole, before the ready-for-review gate; a red run goes to the coder as on
the Build stage's gate, and stops when it is still red after that. When
  a review pass leaves findings open, CI settles first, and red CI that the
  code caused is fixed in the same correction, on the same round. CI is
  watched on the pushed commit, even when an unpushed tests commit sits on top
  of it; a watch that reported on another commit is asked for again on the
  pushed commit, and a second such watch stops the run rather than waiting
  forever. A failure CI reports is never re-run automatically.
- **Deviations from the plan** the coder recorded are listed in the
  ready-for-review and main gate summaries and the final report, each with its
  reason, after the changes it made to the contract, which come first.
- **A stop asks how to go on.** When the run stops on a result or a worker,
  you answer (any reply other than a pick is an instruction):
  - **Your instruction:** the fixer agent does what you said. Your words are
    its consent: it may change the code, or the run's `PLAN.md` or
    acceptance checks when you name them. A change the fix needs in the
    repo's tooling or another module that you didn't name (an ignore entry,
    a helper it has to adjust), it makes and lists in its report; the
    ready-for-review gate shows each one for you to accept or have put back
    (one put back drops out), and the PR description names it. If the fix
    needs a change to `PLAN.md`, an acceptance check, a dependency (a
    manifest or lockfile entry, an install), CI's configuration or
    `.auto-dev.yml` that you didn't ask for, it changes nothing and asks you
    to approve its proposal; once you approve it at a stop, a contract
    change it makes shows with that proposal as its reason. A change to CI's
    configuration, a lockfile or `.auto-dev.yml` it made at your words is
    shown at the gate too, and so is every dependency manifest it changed
    (a manifest also holds scripts, so the script shows one rather than
    refusing it) and a change to the run's settings, each setting with its
    old and new value.
    The files it changed are read from the tree, the run's settings in
    `state.json` included, not from its report (except a file the running
    app left, which it keeps only by naming it); `record` refuses its report
    if its list of changes beyond your words is missing, malformed, or holds
    one that needed your consent; when its result is anything but `FIXED`,
    all of it is put back, settings too.
    It edits a check in the worktree, and the pipeline commits that as a new
    tests commit once its fix is recorded; `autodev.py amend-checks` drops,
    adds or renames a check's `MANIFEST.md` rows.
    Auto mode can refuse an agent's own edit of those files as test removal;
    the `autodev.py` permission rule below covers the command.
  - **I fixed it myself:** only the step that stopped runs again.
  - **Sign off and go on:** the result is accepted as if it passed, and the
    sign-off is named in the ready-for-review gate summary and the PR body. At a wrong
    criterion, signing off keeps it as written, and every
    later worker that judges it is told so. On evidence from the running app
    that failed its check again after a retry, signing off publishes the
    description with those requirements marked as not verified against the
    running system. Never on red CI,
    a confirmed security finding, a possibly planted bug, stale results or
    commits the pipeline didn't check.
  - **Let's talk it through**, or **leave it stopped** (a new session asks
    again).

  Re-running the stopped step costs no round. Whatever a fix changed is
  checked again before the run goes on: the quality gate on changed code,
  and in Phase 6 the coder's verification and a review pass on the changed
  files
  (`skills/auto-dev/references/tables.md`, _Overriding a stop_).

## Stack profiles

A **profile** says how a repo installs its dependencies and which commands make
up its quality gate (test, lint, format check, type check, build). Phase 1
(`autodev.py next --repo`, which does each step below itself and prints the
worker to spawn or the question to ask) gets one in this order:

1. **A saved profile.** If you saved one for this repo on an earlier run, Phase 1
   loads it without asking. A `lookup` worker checks that the repo still uses
   each gate check's tool. When it finds one not adopted, you're asked before
   the run is created: keep the check (if it fails, the coder first tries to
   make it green, which may change the repo; if it is still red, the run stops
   at the quality gate and you can sign it off), leave it out of this run, or
   stop.
   The saved file is never changed (only offered keep or stop when leaving
   the checks out would leave no test check). When the repo's `.auto-dev.yml`
   sets `gate`, its gate replaces the saved one, so there is no lookup and no
   question. An invalid saved profile
   is researched again, and you're offered to overwrite it.
2. **A committed `.auto-dev.yml` that sets both `setup` and `gate`.** The repo
   has declared its profile, so there is nothing to research.
3. **Research.** Otherwise the `profiler` worker reads the repo (CI config, task
   runners, manifests, lockfiles, contributing docs) and drafts a profile, citing
   the file and line each command came from and naming anything it guessed. It
   may also propose `sensitive_paths`: globs of files that hold sign-in,
   session, access-control, payment or secret-handling code under paths that
   don't say so, which the risk re-check then treats as sensitive;
   `property_testing`, the property-based testing library the repo already
   depends on, when its manifest or lockfile lists one;
   `old_code_runs: false`, when setup or the tests write to a shared
   service, so the coder never sets the old code up beside it; and a
   `run_recipe`, how to start the repo's app and use it, taken from the
   repo's own run instructions, process or container files and
   task-runner entries. It also records how the repo writes a commit and a
   PR, so the run's commit and PR follow the repo: the subject's and the
   title's form, which PR template to follow and
   where the evidence goes in it, and the files with written rules for them.
   It reads the repo's rules and CI first (CLAUDE.md, AGENTS.md,
   CONTRIBUTING, a commit-message lint config, a title check), then its PR
   templates, then your own CLAUDE.md and commit or PR skills, then the
   repo's recent commits and merged PRs; where they conflict, the profile and
   `.auto-dev.yml` win, then the repo's rules and CI, then your machine, then
   history, then auto-dev's default (Conventional Commits). It never proposes
   `publish_app_output`: that is yours to set. The
   run shows you the draft and asks: save it for this repo, use it for this run
   only, change something (the profiler redoes the draft as you say, and you're
   asked again), or stop. `autodev.py` writes the saved file.

`.auto-dev.yml` is applied on top in every case. The schema is in
`skills/auto-dev/references/profiles.md`.

**The profile is tested once, before the plan.** Every run now runs the
whole gate once before anything is planned, the whole test suite included even
when CI is watched, so a run takes that much longer up front: once the
worktree is set up, `next` has the orchestrator run every check once, whole,
on the untouched code (`autodev.py quality-gate --base`, a script, no worker).
A green result is cached per commit beside the repo's saved profile, so the
next run on the same base commit, gate and setup skips it. All green: the plan
starts and nothing is asked. A check red there is shown to you before
anything is planned, with its output, one question per check:

- **Fix it in this run:** the planner plans its fix and the coder's build
  makes it, listed as a deviation, so the PR grows past its task only when
  you say so.
- **Sign it off as already red:** it doesn't block the quality gate while it
  fails only the way it did there (every line of its output is one the run
  before the change had, positions, timings and counts that fell aside), and
  the PR's quality-gate section names it. New failures in it are the coder's
  to fix. CI that runs the check stays red, and comes to you when CI is
  checked.
- **Stop.**

A check that failed there only on the run's own files under `.auto-dev/` (a
tool that walks the whole tree) isn't asked about: the coder adds
`.auto-dev/` to that tool's ignore file, as it would for any check. A check
whose command can't run at all (not found, a missing script or module, a
usage error) goes back to the `profiler` first, with its output, to fix the
profile; you confirm the fixed profile as at setup, shown as a diff (save
it, use it for this run only, change something, or keep the profile as it
is), and only the checks it changed run again. A gate from the repo's own
`.auto-dev.yml` is the repo's to fix, so such a check is asked about as a red
check, as is one still broken after the profiler's fix; neither can be
"fixed in this run". The base run is recorded in the run's state: a resumed
run doesn't run it again unless the gate changed.

Workers run the profile's checks through `autodev.py run gate|test`, which runs
the command exactly as the profile lists it, in the run's worktree, and saves
its output, so no worker has to rewrite a command with `cd`, which a
permission check refuses. A check can also give a scoped form (`files`, with
`<files>` where the paths go), so a worker can run it on only the files it
changed or wrote, and a test-ID form (`tests`, with `<tests>` for a list of
test IDs or `<test>` for one, plus a `tests_example`), so it can run only the
tests it names with `--tests`; the profiler looks for both. With no test-ID
form, `--tests` falls back to the file-scoped form on the `--files` given with
it, else to the whole check, and `run` prints which it used. A worker can also
pass the command its own arguments after `--` (`autodev.py run test --files
<path> -- <arg> …`), such as a test-name filter or a `<path>:<line>` target.
Each is quoted as one argument (never shell syntax) and goes where the command
has `<args>`, else at its end. The quality gate
runs each non-test check whole through `run gate <n>`. When CI is watched
and the gate has one test check, it runs that check only on the change's tests
(its `files` form), or leaves it to CI when it can't; with two or more test
checks, or when CI isn't watched, it runs every check whole. The coder runs
any test at any scope, as often as it needs: its brief gives each gate
check's whole line and a test check's ready-to-copy scoped lines, which the
fixer's and acceptance tester's briefs also carry. `run` stops a check at its own timeout: twice the check's whole run as
the quality gate or `verify prep` last measured it, and at least 600 s,
unless it is given `--timeout`; `run gate` counts a check's failed runs and
says when the third has failed, where the coder stops fixing it. Claude Code
moves a Bash call still running after 180 s to the background, so a worker
keeps each command under 3 minutes and waits on a `run` that went to the
background with `autodev.py run wait`, which blocks up to 170 s, then prints
that run's result exactly as `run` would have (or `RUNNING`, to call it
again), so the worker never polls. The one exception is the coder's `verify
prep`, whose acceptance run can take longer: when it goes to the background,
the coder waits for Claude Code's notice that it finished.

A profile may also hold a **run recipe** (`run_recipe`), absent by default:
a `start` command, a `ready` command that exits 0 once the app answers, an
optional `stop` command, optional `seed` and `sign_in` commands, and under
`exercise` how the app is used: `request`, `cli` or `browser` commands and
the `address` it answers at. auto-dev ships no value for any of them and
names no tool: the profile holds what the profiler found in your repo and on
your machine, and you confirm it with the rest of the profile, since a start
command is something a person should approve. Only `autodev.py app` runs the
recipe, for the coder's running-system pass
([*How the build is verified*](#how-the-build-is-verified)):

- `app up` checks that nothing answers yet (a port already in use stops it
  there, with nothing started), runs `seed`, starts the app in a process
  group of its own, waits for `ready` (120 s unless `ready_timeout` says
  otherwise) and runs `sign_in`.
- `app do --condition <id> --expect "<outcome>" -- <arguments>` runs one of
  the `exercise` commands with the coder's arguments, each quoted as one
  word, for one condition of the plan, and records the expectation before
  the command runs.
- `app down` stops the app (the `stop` command, then SIGTERM to the group,
  then SIGKILL) and checks that it no longer answers. The app is also
  stopped when nobody calls `app down` within 15 minutes of it becoming
  ready. A stop that fails is reported loudly (`STOP_FAILED`, with the process group to stop), the
  ready-for-review gate repeats it, and `app up` starts nothing more until
  what was left running is gone.

A recipe lives only in a profile you confirmed: your saved file, or the
draft at the profile question. A repo's `.auto-dev.yml` can turn it off
(`run_recipe: none`) but never supply one, and `validate-config.py` refuses a
recipe block there: text in a repo must not be able to start a process on
your machine that you never saw. A run uses a recipe only when it records
such a profile as its origin. Its commands should write only to ignored
paths or to `$AUTO_DEV_RUN_DIR`: a tracked file changed while the app was up
is put back and reported, and a new file is reported and left in place. A
profile saved before this key has no recipe; add the block by hand, or
delete the file so the next run researches it. `autodev.py app` needs a
POSIX system. The schema is in `skills/auto-dev/references/profiles.md`.

### Where saved profiles live

A saved profile is a YAML file on your machine, outside every checkout, named
after the repo's `origin` remote:

```
~/.config/auto-dev/profiles/<host>/<owner>/<repo>.yml
```

So `git@github.com:acme/web-app.git` is saved as
`~/.config/auto-dev/profiles/github.com/acme/web-app.yml`, and every clone and
worktree of that repo finds the same file. Set `AUTO_DEV_PROFILES_DIR` to use
another directory (`$XDG_CONFIG_HOME/auto-dev/profiles` is used when that is
set). `skills/auto-dev/scripts/profile-path.py <repo>` prints the path for a
repo (setup runs it for you). Edit the file to change the profile, or delete it to have the next run
research it again. It holds only how the stack installs and checks itself;
repo policy such as branches and the iteration budget stays in `.auto-dev.yml`.

### Permissions for unattended runs

`autodev.py` reads and saves the profile itself, so the `autodev.py` rule below
covers it; the orchestrator never touches the file.

- With the Bash sandbox on, add
  `"sandbox": { "filesystem": { "allowWrite": ["~/.config/auto-dev"] } }` to
  `~/.claude/settings.json`, so the script can save there: the profile, and
  each run's `metrics.json` copy (the moved directory instead, if you set
  `AUTO_DEV_PROFILES_DIR`, `AUTO_DEV_METRICS_DIR` or `XDG_CONFIG_HOME`).
- The directory is deliberately not under `~/.claude/`: Claude Code protects
  that folder, and every write there prompts whatever your rules say.

A plugin install keeps its files under `~/.claude/plugins/cache/`, and a run
works in a worktree next to your repo, so both need rules too. Add these to
`~/.claude/settings.json`, replacing `<home>` with your absolute home folder
(a Bash rule matches the command's text, so `~` does not work there):

```json
{
  "permissions": {
    "allow": [
      "Read(~/.claude/plugins/cache/auto-dev-marketplace/auto-dev/**)",
      "Bash(python3 <home>/.claude/plugins/cache/auto-dev-marketplace/auto-dev/*/skills/auto-dev/scripts/autodev.py *)",
      "Bash(python3 <home>/.claude/plugins/cache/auto-dev-marketplace/auto-dev/*/skills/auto-dev/scripts/check-fresh.py *)"
    ]
  }
}
```

- The `autodev.py` rule also covers setup (`next --repo`, which finds, checks
  and saves the profile), lets workers run the profile's gate and test
  commands through `autodev.py run`, and lets the fixer change acceptance checks'
  rows with `autodev.py amend-checks` while the fix you asked for is open. It runs only the commands in the profile
  you confirmed, never one a worker writes. That includes `run --old-code`,
  which runs the profile's `setup` and a probe's command again in a
  throwaway copy of the old code, in the system's temporary folder: only the
  files are isolated, so set `old_code_runs: false` when your setup or tests
  write to a shared service.
- The same rule covers `autodev.py app`, which starts your app with the
  profile's run recipe, when it has one, and runs its `exercise` commands
  with the coder's arguments. Read the recipe's commands before you
  confirm the profile: a start command opens a port on your machine, and
  the coder's arguments go to the `exercise` command's tool as they are,
  so they can name any address and pass any option that tool takes (an
  output file, a config file), though never a second command. With no
  `run_recipe` (or `run_recipe: none` in `.auto-dev.yml`) nothing is
  started.
- One rule per script, not `scripts/*`, so you can leave one out. The
  `autodev.py` rule also covers the test-integrity audit and mutation testing:
  `autodev.py verify prep` runs `check-tests.py`, and `autodev.py mutants run`
  runs `mutate.py`, which edits files in the run's worktree to plant bugs and
  restores them. `mutation.max: 0` turns mutation off; `mutation.standard_max: 0`
  turns it off on standard-risk runs only.
- The `*` for the version survives plugin upgrades. It also matches `..` and
  spaces, so pin the version (`auto-dev/<version>/skills/…`) to be strict, and
  redo the rules after each upgrade. Never start a rule with `*`: it allows
  any folder.
- Installed without the plugin? Use `<home>/.claude/skills/auto-dev/scripts/<name>.py *`.
- To have the run's commit and PR follow your own habits as well as the
  repo's, allow the reads outside the repo: `Read(~/.claude/CLAUDE.md)` and
  `Read(~/.claude/skills/**)` (your `$CLAUDE_CONFIG_DIR` instead, if you set
  it), which the profiler reads while it researches the profile, and a
  `Read(...)` rule for each file of your own the profile's `pr_guidance`
  names, which the orchestrator reads before it writes a commit subject or
  the PR. Without them the profiler skips your own files and says so, and
  the run follows the repo's rules alone.
- Each run works in a worktree beside the main checkout
  (`../<repo>-<slug>`), outside the folder Claude Code started in. Add
  `Read(//<parent>/<repo>-*/**)` and `Edit(//<parent>/<repo>-*/**)`, where
  `<parent>` is the absolute path of the folder holding your repo (for a
  worktree you made yourself, allow its own path instead). With the
  Bash sandbox on, also add that parent folder to `allowWrite`.

`autodev.py next` runs the setup commands and `autodev.py run` the gate, so
the `autodev.py` rule covers the profile's commands during a run. To run the profile's commands yourself
without prompts, add them to the main checkout's `.claude/settings.local.json`
(or to the worktree you made, when the run started in one), which applies to
that repo only. Example in TypeScript:

```json
{
  "permissions": {
    "allow": [
      "Bash(npm ci *)",
      "Bash(npm test *)"
    ]
  }
}
```

A rule matches the command's text, so copy the commands exactly as the profile
lists them. Optional: `Bash(gh run list *)`, `Bash(gh run view *)`,
`Bash(gh pr checks *)`, `Bash(gh pr view *)` and `Bash(gh repo view *)` for
the CI and PR lookups, which the coder uses to read a red run's logs
(`gh api` can also write, so allow it only if you accept that), the Jira tools
if you use a ticket (`mcp__<server>__getJiraIssue` and the transition tools),
and `Skill(code-review)` and `Skill(security-review)` for the review
workers. At the profile question the orchestrator
prints these snippets filled in with your real paths and commands. It never
edits your settings itself.

### `.auto-dev.yml`

The keys most runs touch:

| Key | What it sets |
| --- | ------------ |
| `iteration_budget` | revise rounds per task (default 4) |
| `mutation.max` | mutants kept across the coder's verifications on a high-risk run (default 20, at most 50, `0` = mutation off on every run) |
| `mutation.standard_max` | the same cap on a standard-risk run (default 3, never more than `mutation.max`, `0` = off on standard-risk runs) |
| `gates.post_plan` | turn the post-plan gate on |
| `gates.open_pr` | ask before the first push (off: the draft PR opens before any review) |
| `branches` | `base` (the branch every run is cut from and opens its PR into; one run can name another with `next --repo … --base <branch>`) and `prefix` |
| `ci`, `ci_timeout_minutes` | the CI provider, and how long to watch it (default 30 minutes) |
| `worktree_files` | gitignored files (an `.env`, say) to copy into the run's worktree |
| `security_docs` | the repo's security directives (default: `SECURITY.md`, `.github/SECURITY.md`, `docs/security/*.md`; `[]` = none) |
| `symbol_lookup` | a code-index tool to use instead of `grep` |
| `property_testing` | the property-based testing library the repo already depends on, for a check of a condition that states an invariant (default: none, example-based checks only; `none` turns the profile's off; auto-dev never installs one) |
| `run_recipe` | how to start, use and stop the repo's app for the coder's running-system pass: `seed`, `start`, `ready`, `ready_timeout`, `stop`, `sign_in`, `exercise`. A profile key: in `.auto-dev.yml` only `run_recipe: none` is accepted, which turns the profile's off (default: none, the pass is reported as not run) |
| `old_code_runs` | whether the coder may run a command on the old code as well, in a throwaway copy the profile's `setup` prepares (default `true`; set `false` when setup or the tests write to a shared service such as a database) |
| `publish_app_output` | whether the PR description shows the command lines the coder ran against the running app and the last lines of their output (default `true`, with credentials redacted; `false` shows only the way the app was used, what was expected and the exit code) |
| `sensitive_paths` | globs of files the risk re-check treats as sensitive (replaces the profile's list) |
| `commit_format`, `pr_title_format` | how the repo writes a commit subject and a PR title, each one line with an example (default: a Conventional Commits subject, and the commit's subject as the title) |
| `pr_body` | `template` (the PR template to follow, when not the default one), `evidence_heading` (the heading the evidence block goes under), `sections` (with no template, the headings the repo's PRs use) |
| `pr_guidance` | files with the written rules for commits and PRs, read before writing them (the repo's first, then your own; here only paths inside the repo, your own go in your saved profile) |
| `pr_review.inline_comments` | post the open and advisory review findings on the PR, once the reviews settle |
| `checkpoint_events` | events one session records before it checkpoints (default 80) |
| `continue_workers` | whether a follow-up job goes to the worker that did the job before it, in the same session, and a worker is asked again for a missing result or sent a job it was blocked on twice (default `true`; `false` sends every job to a fresh spawn and stops on a second `blocked`; see *Agent hierarchy* and *Safety*) |
| `jira.states` | the board's state names for In Progress, In Review and Done |

It can also set any profile key (`setup`, `gate`, `test_notes`, …) to override
the profile. `symbol_lookup`, `property_testing`, `old_code_runs`,
`publish_app_output`, `sensitive_paths` and the commit and
PR keys (`commit_format`, `pr_title_format`, `pr_body`,
`pr_guidance`) may sit in either place; `run_recipe` belongs in a profile you confirmed, and
`.auto-dev.yml` can only turn it off. A run copies these settings when it
starts, so editing the profile or `.auto-dev.yml` changes the next run, not
one in flight. Phase 1 (`next --repo`) validates the file with
`scripts/validate-config.py`, so a mistyped key is reported rather than
silently ignored, before anything is created.

## Dependencies

- **Claude Code's built-in tools** only, no other plugins. The `Skill` tool runs
  `/code-review` and `/security-review`.
- **git**, for the run's worktree and branch.
- **`gh`** on your `PATH` and authenticated. It opens and merges the PR,
  watches CI (any CI that reports checks to GitHub, such as GitHub Actions or
  CircleCI), lets the coder read a red run's logs, and lets `next` read the
  PR's comments, ask GitHub who may write to the repository (a token that
  can't read collaborator permissions means no comment is acted on, each one
  listed for you instead) and post the coder's replies. Phase 1 stops if it is missing, signed out, or `origin` isn't on
  GitHub.
- **Python 3.9+** with **PyYAML** (`pip install pyyaml`). Setup (`autodev.py
  next --repo`) stops if either is missing.
- **A POSIX system**, such as Linux or macOS, for the coder's running-system pass
  (`autodev.py app`). Elsewhere the pass is reported as not run; the rest of
  the pipeline doesn't need it.
- **Optional:** the Atlassian MCP for Jira (found by tool name, so it can be
  registered under any server name), a code-index tool named by the
  profile's `symbol_lookup`, a property-based testing library the repo
  already depends on, named by the profile's `property_testing`, and
  whatever the profile's `run_recipe` names to use the app (a request tool, a
  browser-automation tool): auto-dev installs none of them.

The helper scripts in `skills/auto-dev/scripts/` use only Python's standard
library, except where they read YAML:

| Script | What it does |
| ------ | ------------ |
| `autodev.py` | the one entry point: keeps the run's state in `.auto-dev/state.json`, and `autodev.py next` prints the orchestrator's next action (from Phase 1's setup, with `--repo`, on; `autodev.py setup-answer` records the answer to the profile question or the gate-check question). `autodev.py quality-gate` runs the profile's quality gate before the push (a lone test check only on the change's tests when CI is watched), and with `--base` once before the plan, every check whole on the untouched code. `autodev.py run gate\|test` runs one of the profile's checks for a worker, and with `--old-code` runs it on the commit the worktree was cut from, in a throwaway copy (`lib/old_code.py`). `autodev.py verify prep` and `autodev.py mutants run` do the routine steps of the coder's verification and its mutation run. Before the main gate, `next` reads the PR's comments, keeps for the coder only those of people with write access to the repository, and posts the coder's replies (`lib/pr_comments.py`). `autodev.py app up\|do\|down\|run` starts the repo's app as the profile's run recipe says, runs one of the recipe's exercise commands against it for the coder, and always stops it, writing what ran to `.auto-dev/evidence/running/transcript.jsonl` (`lib/cmd_app.py`, `lib/app_run.py`; POSIX only). `autodev.py --help` lists every subcommand |
| `validate-config.py` | checks `.auto-dev.yml`, or a saved profile with `--profile` (setup runs it) |
| `profile-path.py` | prints the saved profile's path for a repo and whether it exists (setup runs it) |
| `exclude-artifacts.py` | makes `.auto-dev/` ignore itself and checks it with git |
| `check-staged.py` | before each commit, checks nothing under `.auto-dev/` is staged |
| `check-fresh.py` | checks each report was produced on the code as it is now |
| `check-tests.py` | the test-integrity audit of the coder's verification, run by `autodev.py verify prep`: it also reports any change to a line an acceptance tests commit added, which only a change the coder recorded with its reason justifies |
| `mutate.py` | the mutation testing of the coder's verification, run by `autodev.py mutants run`; restores every file afterwards |
| `spawn-tokens.py` | the plugin's `SubagentStop` hook (`hooks/hooks.json`): when an auto-dev worker stops, it sums the tokens in the worker's transcript and in those of the agents it spawned (a skill's own subagents, such as `/code-review`'s), and appends one line of counts to the run's tokens file, for `metrics.json`. It always exits 0, so it never keeps a worker from stopping |

## Models and effort

Each worker is its own agent type in `agents/`, which fixes its tools, model and
effort. The types name model families (`opus`, `sonnet`, `haiku`), not versions,
so a new release is picked up without editing the plugin.

| Worker                                   | Agent type                       | Model · effort    | Turn cap |
| ---------------------------------------- | -------------------------------- | ----------------- | -------- |
| Profiler (first run on a repo; a gate command that can't run on the untouched code) | `auto-dev:profiler` | `sonnet` · high | — |
| Planner (also reconsiders the approach after three review passes with must-fix findings) | `auto-dev:planner` | `opus` · high | — |
| Acceptance tester                        | `auto-dev:acceptance-tester`     | `sonnet` · high   | 120      |
| Coder (the build, all corrections, red CI and PR comments among them, each verified by the coder itself) | `auto-dev:coder` | `opus` · medium | 250 |
| Reviewer (every risk level: code, security and the coder's evidence) | `auto-dev:reviewer` | `opus` · high | — |
| Orchestrator lookups                     | `auto-dev:lookup`                | `haiku` · medium  | —        |
| Fixer (your instruction at a stop or the ready-for-review gate) | `auto-dev:fixer` | `opus` · high     | —        |

`next` names each type as `auto-dev:<worker>`; a plugin install lists them as
`auto-dev:auto-dev-<worker>`, and the orchestrator maps one to the other.

The levels start from Anthropic's guidance for the Claude 5.5 models
([choosing a model](https://platform.claude.com/docs/en/about-claude/models/choosing-a-model)),
which says to start at each model's default and tune from your own evals.
The last five below were then checked on small scenarios (planted bugs for
the reviewer, the lookups and the acceptance tester's checks; a ticket with
hidden checks for the coder), each against the stronger setting it replaced:

- **`sonnet` workers run at `high`, Sonnet's default.** At `medium`, Sonnet 5.5
  scores 7 to 15 points lower on Anthropic's coding benchmarks
  ([optimizing for cost and intelligence](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)).
- **`opus` workers other than the coder run at `high`, above Opus's default
  (`medium`).** A worker's miss costs a correction round. 5.0 lowered the planner and the
  reviews from `xhigh` to `high`: the plan is checked before the build (since
  6.0 by the planner's own review of its draft), and the run's time to its
  first push matters more.
- **The coder runs at `medium`, Opus's default.** Its misses cost a
  correction round too, but in the scenarios `medium` missed nothing the
  ticket stated: it built every condition correctly, as `high` did, at a
  little under two-thirds of the cost and in half the time. The one
  difference was a rounding flaw in existing code the change calls, which
  the ticket didn't mention: `high` avoided it in 3 of 3 runs, `medium` in
  2. The plan and the acceptance checks state what to build, and the
  coder's own verification and the review check the result.
- **The acceptance tester runs on `sonnet`.** Its checks are the build's
  contract, so a weak one lets bad code pass, but in the scenarios (3 runs
  each) Sonnet's checks were as good as Opus's. Every new-behavior check
  failed on the untouched tree, every run's checks caught all 8 planted
  bugs, and both models' false alarms on correct builds came from the same
  gaps in the plan. Two Sonnet runs also caught builds that showed a
  downgrade's total as negative. Sonnet cost about half as much and took
  about a third less time.
- **The reviewer runs at `high` by default.** In the scenarios, `high` found
  every planted bug that `xhigh` did, in a little over half the time; the plan
  still asks for `xhigh` on a large change, and a high-risk run always gets it.
- **The security review runs on `opus`, not `fable`, on sensitive paths too.**
  Both found every planted hole, and `fable` costs about 2.5 times as much per
  token.
- **Lookups run on `haiku`.** Haiku answered as accurately as Sonnet, for a
  fraction of the cost.

The orchestrator runs on the session's model; `sonnet` at medium effort is
enough, since `next` makes the decisions and the workers do the judging. To
retune a worker, edit the `model:` / `effort:` (or `maxTurns:`) frontmatter in
`agents/<name>.md` and the tables in `SKILL.md` and this README;
`tools/check-repo.py` fails when they disagree.

The coder and the acceptance tester cap their turns (`maxTurns`), so a spawn
that loops stops instead of running on. A capped spawn stopped at its cap
writes no result file; `next` first asks it to write one, then sends it out
once more, told to keep its edits and finish (see _Safety_).

Any worker that ends without its result file is asked for it first, by a
message to that same agent, before it is spawned again, when three things
hold: the plugin is installed (its hook records which agent stopped, and
when), the worker was sent out in this session, and `continue_workers` is on.
The ask comes on the `next` right after the worker returns. Setup's workers
(the profiler, before the run exists) are never asked.

The reviewer's effort is set per run: this is how review depth follows risk,
rather than by adding reviewers. The planner writes a `Review effort:` line in
`PLAN.md`: `high` by default, `xhigh` for a large change (many files, or logic
across several modules). On a high-risk run the reviewer runs at `xhigh`
whatever the plan says. The orchestrator passes that effort to the reviewer
(the `EFFORT` line), overriding the agent file's `high`. On a first review,
the reviewer runs its nested `/code-review` at that effort too; a
correction's re-review skips it.

## The `.auto-dev/` scratch directory

Each run creates `.auto-dev/` in its worktree for the artifacts phases hand off.
It is scratch, not part of your project: the pipeline never commits it, and
writes a `.gitignore` containing `*` inside it, so even a stray `git add -A`
can't stage it. A committed `.auto-dev.yml` is separate and is *not* excluded.
Each artifact's template is in `skills/auto-dev/templates/`.

| Path | Written by | Holds |
| ---- | ---------- | ----- |
| `profile.md` | Phase 1 | the resolved stack, where the profile came from, commands, branches, CI and Jira settings, and how the repo writes a commit and a PR |
| `state.json` | `autodev.py` only | the run's state: phases, size check, gates, budget and every round spent, the gate's run on the untouched code (`base_gate`) and each quality-gate run (`gate_runs`), what the codes the last gate showed stood for (`gate_codes`), and the sealed copy of the contract its changes are compared with (`contract`) |
| `WORK_LOG.md` | generated from `state.json` | the same, for people to read |
| `setup.log`, `setup.json` | `autodev.py init` | the setup commands' output and result |
| `profile-origin.json`, `profile.yml`, `profile-retry.yml` | Phase 1 (`next`) | where the run's profile came from (the saved file and the checks left out of this run or kept at the gate-check question, a draft kept for this run only in `profile.yml`, or `.auto-dev.yml`), so a failed setup is retried from it, and for a saved profile each lookup setup made (its result and seconds, for `metrics.json`); `profile-retry.yml` is the profile a retry re-read |
| `briefs/`, `returns/` | `autodev.py`, each worker | each worker's brief, and the result it returned; beside the brief of a follow-up job `next` offers to the worker that did the job before it, the short brief of what changed (`<worker>-<n>.continue.md`) |
| `tmp/` | workers; `autodev.py run` (`tmp/run/`); the run recipe's commands (`tmp/app/`) | long command output, what the run recipe's commands keep between them (`tmp/app/`, which they get as `$AUTO_DEV_RUN_DIR`), and the change's diff the reviewer hands `/security-review` (`security-review-cut.diff`); `tmp/run/records/` holds each `run`'s record and result, which `run wait` reads; `tmp/run/timings.json` holds how long each check's whole run took, measured by the quality gate and `verify prep`, for `run`'s default timeout |
| `HANDOFF.md` | a checkpoint, or the user asking to stop | the brief for the next session |
| `app-appeared.json` | `autodev.py app down` (for the coder's running-system pass) | each new file the running app left in the worktree, with its session: kept out of the change set and the tree hash, and refused by `commit` (the run stops and asks you) until it is deleted, listed in the repository's local exclude file (unstaged first if it is in the index), or named for the change: by the fixer's Changed list, which is how your answer at the stop keeps it. A worker's own run rewriting it takes nothing in (`lib/appeared.py`) |
| `metrics.json` | `autodev.py next`, each time it completes or stops the run | the run's numbers for tuning auto-dev: spawns per worker, and each spawn's seconds and tokens (input, output, cache read and cache write), and whether a follow-up offered to the worker that did the job before it went there or to a fresh spawn; how long each gate waited for you, kept apart from the workers' time; rounds spent, left and added; stops by their number; refused results; review findings kept and dropped; events and the build's diff size. It also keeps the numbers that will decide whether a later release folds a worker away: each lookup by who asked it (`lookups`). A spawn's seconds run from one `next` call to the next, so they include the orchestrator's own turn. Tokens come from the plugin's hook (`skills/auto-dev/scripts/spawn-tokens.py`), which writes them to `<branch>.tokens.jsonl` beside the copy below; without the plugin install they are `null`, never estimated. Counts and times only, no code or task text. `next` writes the same file to `~/.config/auto-dev/metrics/<repo>/<branch>.json` (or `$AUTO_DEV_METRICS_DIR`, or `$XDG_CONFIG_HOME/auto-dev/metrics`), so it outlives the worktree. `tools/compare-metrics.py` sets two or more of these files side by side, per worker, with the difference (format and keys: `skills/auto-dev/scripts/lib/metrics.py`) |
| `PLAN.md` | Phase 2 (and the coder, for a condition it adds or changes during the build) | the plan: the conditions (the testable contract), size check, risk tier and build steps |
| `acceptance/` | Phase 3 (the tester; its repairs after a plan revision, and the coder's rows for a condition it added during the build) | the checks' `MANIFEST.md` (the checks themselves are ordinary test files in the worktree, committed before the build), their runs on the old code (`base-run/`), and `AMBIGUOUS.md`, a condition the tester found reads two ways |
| `blocked/` | Phases 4–6, coder | build steps the coder stopped on, for the planner (`coder-<n>.md`, one `- step <n>:` line each, from which `record` reads BLOCKED; a re-spawn after a coder ran out of turns gets the earlier spawn's list apart, as `coder-<n>.earlier.md`) |
| `base-gate/` | `autodev.py quality-gate --base` (Phase 1, before the plan) | one report per quality-gate check, run whole on the untouched code, and a failing check's whole output beside it (`<REPORT>.txt`), which later gate runs compare with; a file a check wrote there, as it left it, before it was put back (`rewritten-<n>/`) |
| `profile-fix/` | the profiler (Phase 1, before the plan) | its fix to the run's profile for a gate check whose command could not run on the untouched code (`draft-<n>.yml`) and its report (`profiler-<n>-answer.md`), for you to confirm |
| `lint/` | `autodev.py quality-gate` (Phases 5–6) | one report per quality-gate check |
| `SPEC_EVAL.md`, `evidence/` | Phases 4–6, the coder, at the end of every build, correction and verification | the coder's evidence: its verdicts, with the level each condition was checked at and the behavior changes no condition asked for, and what it ran: `verify prep`'s audit, change set, acceptance run, its exit code and starting tree (`evidence/integrity.txt`, `changes.diff`, `acceptance.txt`, `prep.json`, `tree-start.txt`) and one evidence file per condition (`evidence/<id>.txt`, such as `evidence/P1.txt`); its probes' runs on the old code (`evidence/old-code/`); the mutants it chose (`evidence/mutation-set.json`) and runs this time (`mutants.json`); and the files `autodev.py mutants` writes and keeps across verifications (`mutation-*`, `mutate.*`). The reviewer judges it |
| `evidence/running/` | `autodev.py app` (for the coder's running-system pass) | the running-system pass, written by the script (`check-artifact` cross-checks it against the recipe and the session's files before it accepts a `running system` level): `transcript.jsonl` (one JSON line per command the recipe ran and per `app do`: the command, its exit code, the time, the tree hash and its last output lines; an `app do` line also names the condition, the expectation written before it ran and any file it left), each command's whole output (`s<k>/`), a folder per condition for files such as a screenshot (`<id>/`, such as `P1/`), the session's state (`session.json`), and a tracked file that changed while the app was up, as it was left, before `app down` put it back (`tree/s<k>/`). The PR description's "against the running application" lines are generated from these files, which `next` and `pr publish` check before anything is published; nothing here is committed or uploaded |
| `review/`, `CODE_REVIEW.md`, `SECURITY_REVIEW.md` | Phase 6 | the reviewer's calls on its own findings (`review/pass-<n>/JUDGMENT.md`), the code review built from them (with the report as it stood before the pass, `CODE_REVIEW.before.md`, and the pre-existing findings listed for you), the security review, and the review's required changes for the coder (`review/pass-<n>/corrections.md`, `review/security-corrections.md`) |
| `pr-body.md`, `pr-write.md`, `pr-output-comment.md` | Phase 6 | the generated PR description (the script's: its digest is in `state.json`, and `pr publish` refuses it once edited); the sections of it the orchestrator writes (the summary, the Assumptions to check, a template section), with the text they draw on and the written rules to read first, which `pr publish` puts into the description; and output moved out of it when too long |
| `ci/` | Phase 6, the coder | its summary of red CI, one line per red check: what failed, in its own words, and whether the change caused it or a person is needed (`coder-<n>.md`); stop #15 names it, for you to read |
| `comments/` | Phase 6, `next` and the coder | the PR's comments `next` gives the coder (`round-<k>.md`: those from people with write access, whole), the rest listed by author and link for you (`others-<k>.md`), the coder's replies (`replies-coder-<n>.md`), and each reply as `next` posted it (`post-<id>.md`) |
| `contract/` | `autodev.py`, when a brief or a gate needs it | `diff.md`: every change to the contract since the checks were sealed, each with its reasons and its whole unified diff, which the reviewer reads |
| `merge/` | Phase 6, `autodev.py next` | the coder's required changes when the base merge `next` made left conflicts (`base-<n>.md`): the files to resolve |
| `deviations/` | Phases 4–6, coder | each plan step the coder built differently, and each change it made to the contract (a check changed, a condition added or changed), and why (`coder-<n>.md`), for the reviewer and the ready-for-review gate |
| `spec-problems/` | Phase 6, the reviewer | a condition the reviewer found wrong or missing in `PLAN.md` (`reviewer-<n>.md`; one marked `(blocking)` stops the run), for you to decide at the ready-for-review gate |
| `lookups/` | any phase | lookup answers |
| `tree/` | `autodev.py record` | a repo file a worker that never changes the repo changed anyway, as the worker left it, before `record` put it back (`tree/<worker>-<n>/<path>`) |
| `override/` | at a stop or the ready-for-review gate's fix, the fixer and `autodev.py next` | the fixer's report (`fixer-<n>.md`: what it changed, what of that went beyond your words, or its proposal); the run's `PLAN.md` and checks as they were before it ran (`fixer-<n>.before/`), and, when it ended without fixing, the repo files it changed, as it left them, before they were put back (`fixer-<n>.after/`) |

## Safety

Autonomous but bounded:

- **One iteration budget per task** (default 4 revise rounds) covers every fix
  loop (a review pass's open findings and red CI share one; people's comments,
  or red CI alone, get their own), one round each. A correction for red CI
  alone that finds nothing in the change to fix gives its round back: a
  person is needed, and the run stops once to say so. No plan revision spends a
  round. The tester's one more go for gaps is free, once; the planner's
  decisions on a condition that reads two ways or a `BLOCKED` step are free,
  up to three in a row each; and a red gate's corrections (up to two) are
  free: past that the run stops and asks you (a condition that still reads
  two ways doesn't stop it: the run builds the tester's reading, and the
  ready-for-review gate asks you). A question carried to that gate costs no
  round. When the budget runs out the run
  stops, names what is still open and asks how to go on: add 1, 2 or 3 rounds
  (or type a number, up to 10), and the run carries on from the step that
  stopped; tell a fixer what to do instead; or leave it. Review findings
  before the PR is marked ready don't stop it: they go to the ready-for-review
  gate, which names each one, and you decide: ship them listed in the PR, add
  a round there to fix them, or name what to fix first (that fix spends no
  round). You can add rounds any time you ask for them. It never adds rounds
  unasked. Review rounds are capped in kind
  too: after three review passes in a row each found must-fix issues, the
  next correction first goes to the planner to reconsider the approach,
  instead of asking the coder for one more patch.
- **A worker is asked again before it is replaced or the run stops.** A
  worker sent out in this session that ends without writing its result file
  is first asked, by a message to that same agent, to write it from the work
  it already did (when the plugin's hook saw that agent stop; see _Models and
  effort_). A worker that returns `blocked` twice running on the same job is
  sent the job back once, told to find another way past what stopped it (a
  refused command through `autodev.py run`, or another tool): to that same
  worker in this session, or to a fresh one after a checkpoint. A third
  `blocked` stops the run and asks you, and so does a lookup's second. With
  `continue_workers: false`, neither happens.
- **A capped worker gets one more go.** The coder (250 turns) and the
  acceptance tester (120) cap their turns, so a spawn that loops ends. One
  that ends without writing its result file, and didn't write it when asked,
  is sent out once more, as a new brief that tells it to keep the edits its
  earlier spawn made and finish (in the same session, to that same worker,
  whose turn count starts again on the new job); a second miss stops the run
  and asks you. Any other worker that returns no result is sent the same brief
  again, up to three spawns.
- **The contract is yours, and no change to it is silent.** Once the
  checks are committed, the coder (when the build shows a check or a
  condition wrong, or one missing), a plan revision, and you (through the
  fixer, which asks you first before it changes them, CI's configuration or
  a lock file beyond your words, and shows you every dependency manifest it
  changed, since a manifest also holds scripts) may change the conditions
  and the checks. Every difference from the
  sealed copy in `state.json` is listed, with its reasons, for the reviewer
  and at the gates (the ready-for-review gate first, the main gate one made
  since), so nothing merges without you seeing it; a file the comparison
  can't read stops the gate (exit 2), never shows as no change. Workers are
  told never to edit `state.json`; the copy's stamp catches an accidental
  edit, which the gates name, not a worker set on forging it. The reviewer,
  when it finds a criterion wrong or missing, reports it, and the
  ready-for-review gate asks you before the PR leaves draft; the run stops
  mid-way only when it finds the conditions contradicting.
  CI logs and PR comments reach only the coder, and only the comments of
  people with write access to the repository; the script decides who those
  are, never a worker. The coder may build a plan step differently only to make
  it work, and every such deviation is shown to you. A worker that judges
  against `PLAN.md` and edits it is refused by `record`, whatever it
  returns.
- **It stops and reports** rather than commit a red build, weaken a security
  control, or carry on when a planted bug may be left in the tree, the build
  edited a submodule, a commit holds code no result checked, or CI reported
  twice on a commit other than the one it waits for.
- **It does the safe git chores itself, and checks them.** A base the PR
  conflicts with is merged in (never rebased), and pushed commits it can
  fast-forward to are brought in; either way the code is verified, gated and
  reviewed again before anything is pushed, and none of it spends a round. It
  never force-pushes and never re-runs a CI failure for you, and what a base
  merge changes in the acceptance checks is shown to you at the gates.
- **It stops what it starts.** The repo's app runs only when the profile you
  confirmed has a run recipe, only through `autodev.py app`, and only that
  recipe's commands. The script refuses to start when something already
  answers at the app's address, stops the app's whole process group when the
  coder is done, 15 minutes after it became ready, or when it never does,
  and says loudly when a stop failed, naming the process group, and starts
  nothing more until it is gone. It never deletes a file to tidy the tree: a
  tracked file changed while the app was up is put back with a copy kept,
  and a new file is left, recorded and kept out of every commit: the run
  stops and asks you before a commit while it is there. An app that would not start is reported
  as not verified, never as a pass, and never stops the run.
- **It never publishes evidence that is not there.** When the coder's
  report says a requirement was checked against the running app and the
  script's record of that run is missing, changed or for other code, the run
  stops before the PR description is written; a retry has the coder verify
  again, observing anew, and only you can choose to publish without it, marked as
  not verified. Two `pr publish` refusals in a row because that evidence
  changed after the description was generated stop the run too.
- **Nothing reads a tree that may hold a planted bug.** The mutation runner
  is detached, so it can outlive a coder that died or a session that
  ended. While one is still going with no worker out, `next` has the
  orchestrator wait for it (`autodev.py mutants wait`) and spawns nothing,
  and `app up` and `run --old-code` refuse to start while it goes.
- **It never acts on stale results.** No gate is asked, and no PR description
  written, on results checked against other code. A result that is stale again
  right after its own re-run stops the run.
- **It refuses a quality gate with no test command**, which would pass by having
  nothing to check.
- **It merges into the run's base branch only through a PR**, only after your approval, and if
  `gh pr merge` is refused it tells you why instead of working around branch
  protection.

No stop is a dead end. Each one asks how to go on, in the session that hit it
or a new one: your instruction to the fixer, a retry once you fixed the cause
yourself, or, where it is safe, a sign-off (above). Only the step that stopped
runs again, not the run. A push to the PR branch from elsewhere is brought into
a clean worktree and checked again with no stop; it stops the run only when it
diverged from the run's own unpushed commit or a correction is uncommitted,
until you bring those commits in. One pushed from the worktree is checked
again with no stop. A correction the
run checked that you commit (and push) yourself once its review pass is done
is recorded as the verified commit, not asked for again; one you commit while
that pass is still out is reviewed again. The budget stop offers 1, 2 or 3
more rounds as its answers.

## Repository layout

```
.claude-plugin/         plugin.json (name, version) and marketplace.json
agents/                 one agent type per worker: tools, model, effort, and the
                        instructions every spawn of it needs
hooks/hooks.json        the plugin's hook: each worker's tokens, for metrics.json
skills/auto-dev/
  SKILL.md              the orchestrator's spine: the rules and the `next` loop
  references/           one runbook per stage (plan, build, ship), the
                        shared tables, the profile schema and the Jira steps
  templates/            the artifact templates, the review rubric and the planner's
                        self-review checklist, which workers read by path
    instructions/       the parts of a worker's instructions only some spawns need
                        (a mode, a step a setting turns off), which its brief
                        carries when they apply
  scripts/              the Python helpers listed under Dependencies
    lib/                shared code for autodev.py and the other scripts
                        (not run directly)
  evals/                evals.json (pipeline evals, with fixtures in files/)
                        and trigger-eval.json (should / shouldn't trigger)
bench/                  the benchmark: a headless driver, task sets with hidden tests,
                        the prototype arms and the baseline results (bench/README.md);
                        not part of the plugin a run loads
tests/                  unit tests for the helper scripts, tools/, bench/ and the eval fixtures
  fake_gh/              a fake `gh` that plays back scripted responses
tools/check-repo.py     checks that the repo's files agree with each other
tools/check-pr.py       checks a branch name and PR title against the conventions
tools/check-identity.py checks that no file names the person committing (run by the pre-commit hook)
tools/run-tests.py      runs the test suite with its test classes in parallel
tools/eval-run.py       gives each pipeline eval its own branches of the fixture repo, and cleans them up
tools/compare-metrics.py sets runs' metrics.json side by side, per worker, with the difference
ruff.toml               lint config
.github/                CI workflows (checks, PR conventions) and the PR template
.githooks/              the pre-commit hook (turn on with `git config core.hooksPath .githooks`)
CLAUDE.md               conventions for agents (and people) changing this repo
UPGRADING.md            what changed in each release, and whether a run in flight resumes
```

## Contributing

Before pushing, run the same checks CI runs:

```
ruff check .
python3 tools/check-repo.py
python3 tools/run-tests.py
```

Before opening a PR, check its branch name and title with `python3
tools/check-pr.py --branch <branch> --title "<PR title>"`; CI runs the same
check.

Turn on the pre-commit hook once per clone with `git config core.hooksPath
.githooks`. It runs `tools/check-identity.py`, which stops a commit when a
staged file names you: your git name or email, the email's local part, your
login name or your GitHub username. The repo's `<owner>/<repo>` slug and the
author and owner names in `.claude-plugin/*.json` may name you.

Branch and PR conventions, the README checklist, the language-agnostic rules,
the rules for changing a script and how to run the pipeline evals are in
[`CLAUDE.md`](CLAUDE.md).
