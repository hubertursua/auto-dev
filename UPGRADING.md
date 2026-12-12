# Upgrading auto-dev

What changed in each release, and whether a run started on the previous version
can resume on the new one. Newest first. The current version is in
`.claude-plugin/plugin.json`.

## Upgrading from 7.0

- **What stays as it is, in the brief.** A *C. Changes* item marked
  "Unchanged" names only what you would expect to stay as it is. When leaving
  something as it is means a part of the product you'd expect to show the new
  behavior won't, the brief asks you as a decision under *B. Decisions to
  confirm* instead.
- **Brief labels hold across revisions.** An item that changes into something
  else gets a new label, and a removed item stays in the brief as
  `Removed: <why>`, so an answer you gave by label still points at the item
  you meant.
- A 7.0 task in progress picks up on 7.1: its `.auto-dev/` files are read the
  same way.

## Upgrading from 6.0

7.0 replaces the worker pipeline with a page of instructions the session
follows, and adds a setup skill. The benchmark showed the pipeline's workers
and scripts made runs cost many times more without making them more accurate
than one Opus session with good instructions. The few things that must never
happen (a merge without you, a force push, a red PR merging) are now enforced
by Claude Code's and GitHub's own settings, which `/auto-dev:setup` sets up.

- **A run in flight on 6.x does not resume.** Finish it before you update,
  or on the `v6.0.0` tag.
  7.0 keeps no run state of its own: a new session picks up from the branch,
  the PR and `.auto-dev/` ("auto-dev continue").
- **auto-dev no longer merges.** It hands over a draft PR, or a ready one when
  you say so and CI is green, and you merge. It doesn't move a Jira ticket.
- **No worktree of its own.** 7.0 works on a new branch in the checkout you
  start it in. Once a 6.x run is finished, remove its worktree (`git worktree
  remove <path>`) and its `.auto-dev/` folder (`state.json`, `WORK_LOG.md`,
  `HANDOFF.md` and the rest).
- **The plan brief.** auto-dev writes its plan for itself in
  `.auto-dev/PLAN.md`, then shows you a short brief, `.auto-dev/BRIEF.md`, and
  waits for your approval before it changes any code. The brief is a labeled
  document: A. Understanding, B. Decisions to confirm (a second reasonable
  reading of your request among them), C. Changes, D. Risks. Answer it by
  label ("B1: no"). To skip the stop, say so in the request or in the repo's
  CLAUDE.md.
- **Review before the hand-over,** with or without a PR: the session runs
  `/code-review` (and `/security-review` when the change touches input,
  authentication, secrets or data access) instead of a separate reviewer.
- **Gone:** the seven worker agents, `autodev.py` and every script, the
  plugin's `SubagentStop` hook and `metrics.json`, `.auto-dev.yml`, saved stack
  profiles, risk tiers and the size check (a task too big for one PR is now a
  decision in the brief), the ready-for-review and main gates, mutation
  testing, acceptance checks, scripted Jira, the scripted resume
  (`HANDOFF.md`), the PR-comment triager, and the eval suite. "auto-dev
  continue" still picks a task up, and auto-dev still handles a PR's review
  comments when you ask it to.
- **What you can remove.** Put the repo's check commands in its CLAUDE.md;
  `/auto-dev:setup` offers to move them there from an `.auto-dev.yml` or a
  saved profile. After that, `~/.config/auto-dev/` (profiles and metrics) can
  be deleted, along with agent files you linked by hand into
  `~/.claude/agents` and the permission rules 6.0's README had you add for the
  profile folder, the plugin's scripts and the run's worktree.
- **`.auto-dev/` holds only `PLAN.md` and `BRIEF.md`,** and keeps itself out
  of git with a `.gitignore` inside the folder. auto-dev no longer touches
  `.git/info/exclude`; an `.auto-dev/` line an earlier run added there is
  harmless and can stay. If a formatter or linter in your checks walks the
  whole tree without reading nested ignore files, add `.auto-dev/` to its
  ignore file (setup offers to).
- **`/auto-dev:setup`** (new) audits a repo and sets up, with your consent,
  the check commands in CLAUDE.md, Claude Code permission rules that deny
  merging and force pushes and allow the checks, and the ignore files. It
  only proposes a GitHub ruleset for the default branch, with the command to
  create it.
- **Model.** The session writes the code, so run it on Opus.

## Upgrading from 5.3

6.0 measures what each worker spawn costs and stops paying for what a worker
repeats: one reviewer at every risk level instead of a high-risk panel, the
planner reviews its own plan instead of a plan critic, the coder verifies its
own work instead of a separate verifier and reads red CI and PR comments
instead of a triager, a worker's brief carries only the instructions its mode
needs, and a worker's follow-up job can go back to that same worker. It also
gives the workers room to act where 5.3 stopped the run: the coder fixes a
gate failure it can, changes the contract the build shows wrong (shown and
judged), the scripts merge the base and re-watch CI, `record` checks substance
rather than form, and questions about the contract wait for the
ready-for-review gate. A happy path takes 3 spawns to the first push and 4 to
ready-for-review, and a high-risk run now takes the same spawns as a
standard-risk one. A saved profile or `.auto-dev.yml` that validated on 5.3
still does (one that sets `held_back_checks` gets a warning: the key is no
longer used).

- **A run in flight on 5.x does not resume.** The run state is schema 6.
  `autodev.py resume` reports a 5.x run (schema 5) as `OLD-VERSION` and names
  5.3: finish it on auto-dev 5.3, or remove its worktree (`git worktree remove
  <tree>`) and start again. A 5.x run that already ended or stopped is
  `FINISHED`, as a 4.x one is: to override its stop, finish it on 5.3, and if
  you chose to remove its worktree and it is still there, remove it yourself.
- **The planner reviews its own plan; the plan critic is gone.** In its
  write job, once PLAN.md is written, the planner reads
  `templates/plan-self-review.md` and fixes its own draft (the ask, whole and
  no more; conditions a test can decide; grounded in the code; covered both
  ways; risk raised, never lowered; size and order). It writes no review file,
  and it gains the `Edit` tool to fix PLAN.md in place (still the only file it
  may change). The agent type `auto-dev:plan-critic`, `templates/PLAN_REVIEW.md`,
  the `plan-review/` folder and the critic's plan-revision round are gone; the
  Plan stage spends no round. The post-plan gate still runs on a high-risk
  plan or when `gates.post_plan` asks for it, and a tier the self-review
  raises to high turns it on. If you linked the agents by hand (*Install
  without the plugin* in `README.md`), remove the stale `plan-critic.md` link.
- **One reviewer at every risk level.** The agent types `code-reviewer`,
  `review-judge`, `security-reviewer` and `security-reviewer-sensitive` are
  gone, with the panel's re-votes and `autodev.py votes` and `autodev.py
  security-reviewer`. Every review pass spawns `auto-dev:reviewer` alone, for
  code, security and the coder's evidence; depth follows risk through its effort
  (the `EFFORT` line): the plan's `Review effort:` on a standard-risk run, at
  least `xhigh` on a high-risk one, whose brief also carries the weighting for
  sensitive paths when the change touches them. A finding on code the change
  didn't touch is listed in CODE_REVIEW.md's new `## Pre-existing` section and
  at the ready-for-review gate, and never blocks. After three review passes in
  a row each found must-fix issues, the planner reconsiders the approach before
  the coder's next correction. CODE_REVIEW.md has no `Votes` columns and no
  `Pending re-vote` or `Security leads` section, and its confidence is Low when
  the reviewer's coverage was partial. `review-build` has no `--solo` flag. If
  you linked the agents by hand (*Install without the plugin* in `README.md`),
  remove the stale `code-reviewer.md`, `review-judge.md`,
  `security-reviewer.md` and `security-reviewer-sensitive.md` links.
- **A follow-up job goes to the worker that did the job before it.** In the
  same session, the planner's revision, the coder's correction (after the
  review, red CI or the quality gate) and its verification, a refused result's
  retry and a capped worker's re-spawn go to the
  worker that did the earlier job: `next` prints a `CONTINUE` line under the
  `AGENT`, and the orchestrator sends the `PROMPT` to that worker with the
  SendMessage tool. The worker reads a short brief of what changed
  (`briefs/<worker>-<n>.continue.md`); when the worker can't be reached, a
  fresh spawn reads the whole brief, and the run never stops for it. A judge's
  later look (the reviewer, and the acceptance tester's repair mode), the
  planner's revision that reconsiders the approach after
  three review passes, and any job after a checkpoint or `resume` always gets
  a fresh spawn. A continued
  worker's turn count starts again. **New `.auto-dev.yml` key:**
  `continue_workers`, default `true`; `false` sends every job to a fresh
  spawn. A saved profile can't set it.
- **A worker is asked again before it is replaced or the run stops.** In the
  same session, a worker whose agent ended without writing its result file is
  first asked, by a `CONTINUE` line naming its own job and agent, to write it
  from the work it already did (the same brief; it needs the plugin's hook,
  which tells `next` the agent stopped and which one it was). With the hook,
  `next` no longer waits for a worker it saw stop: the ask comes on the `next`
  right after the worker returns, with no `next --reissue`. Only when the ask
  brings no result file is it re-spawned as before; the ask doesn't count
  toward the three spawns of stop #7, and `metrics.json` lists it as an
  attempt of the same brief, offered to its own job. A worker that returns
  `blocked` twice running on the same job is sent it back once, told to find
  another way (a refused command through `autodev.py run`, or another tool):
  to that worker in the same session, to a fresh spawn after a checkpoint.
  Stop #6 comes at the third `blocked`, and its report says three times; a
  lookup still stops at its second. With `continue_workers: false` both keep
  the old behavior.
- **The coder fixes the gate failures it can.** A red quality gate gets up
  to two coder corrections before the run stops (#9), both at no round; the
  second runs only when the first changed what fails (the same failing checks
  with the same output tail, numbers left out; `gate_runs[].outputs` records
  that digest per check). A red whole-gate run after CI turns out unwatchable
  goes to the coder the same way instead of stopping at once. When a check
  fails only on the run's own `.auto-dev/` files (a tool that walks the tree
  and doesn't read `.gitignore`), the coder adds `.auto-dev/` to that tool's
  ignore file and records it as a deviation; list `.auto-dev/` there yourself
  to skip that. It still never changes a gate command.
- **The coder verifies its own work; the verifier is gone.** Before it returns
  a build or a correction, the coder does what the verifier did: `autodev.py
  verify prep`, every acceptance check, its own probes, the mutation check
  (`autodev.py mutants run`), the runs on the old code and, with a run recipe,
  the pass against the running app; it writes `SPEC_EVAL.md`, the evidence per
  condition. `record` refuses a coder's `BUILT` with no `SPEC_EVAL.md`, with a
  condition missing from it, a verdict that isn't one of `met`, `partial`,
  `unmet`, `manual`, a `Tree:` line that isn't the code as returned, or no
  `verify prep` in that job on that code (`evidence/tree-start.txt`); the
  level and running-system checks `check-artifact` made on the verifier's
  report now apply to the coder's. A condition the code fails is the coder's to
  fix, and so is a fault the running app shows (with a test of its own). The
  agent type `auto-dev:verifier` and its result tokens (`ALL_MET`, `CORRECT`,
  `REPAIR`) are gone; the coder may return `MUTATION_LEFT_CHANGES`, which is
  stop #10 now, in the Build stage too. A review pass spawns only the reviewer.
  The coder has a new `verify` mode, which `next` spawns at no round when
  another worker (the acceptance tester's repair, the fixer) or an outside
  commit changed the code since its last verification, or PLAN.md's
  conditions changed (a fix, or your own edit at a stop), when the risk
  re-check raises the tier after the build (to extend its mutation check to
  the high-risk cap with `autodev.py verify prep --tree-only`, keeping the
  rest of its evidence), and when you retry the stop for missing running-app
  evidence. The coder's turn cap is 250 (was 150). An Unjustified test change
  still open at the ready-for-review gate is now a question there, not a
  stop. If you linked the agents
  by hand (*Install without the plugin* in `README.md`), remove the stale
  `verifier.md` link.
- **The reviewer judges the coder's evidence.** It reads `SPEC_EVAL.md`
  against the diff and the checks, re-runs a check or two, and raises a
  finding in the new must-fix category `evidence` when a condition's evidence
  doesn't show it holds; a condition the coder left unmet is a correctness
  finding, and a test change it left Unjustified a tests finding. These go to
  the coder through the usual correction; a correction that answers only an
  `evidence` finding, with new evidence and no code, is reviewed in a pass of
  its own, and evidence-only passes don't count toward the planner's
  reconsidering.
- **The coder owns the contract changes the build reveals.** It may now edit
  PLAN.md's conditions and MANIFEST.md's rows: it changes an acceptance check
  the build shows wrong (or removes it), adds a condition for a gap (its
  checks' Base run reads `not run (added during the build)`), and changes a
  wrong condition, and the run doesn't stop for any of these. The
  acceptance tester now writes its checks in test files of their own (never
  added to a test file the repo has, never inside a source file; a build or
  manifest file that registers one, and its fixtures, go under MANIFEST.md's
  new `## Other files`), and the coder writes its own tests anywhere but
  those files. The first tests commit seals a copy of the contract in
  state.json's new `contract`, which never changes afterwards (each
  condition's block, Context and Assumptions, the risk tier and review
  effort, every MANIFEST.md row, the bytes of the files that commit brought;
  not a build file the tester edited to register a check),
  with a stamp that catches an accidental edit; `commit-tests` exits 2 when
  it can't read what it seals. Every difference from it is shown, with the
  reasons given for it as it is now (the coder's ``- check changed: `<path>`
  — <why>``, `- check added:`, `- check removed:`, `- check moved:`,
  `- condition added:`, `- condition changed:`, `- not automatable
  changed:` or `- plan changed:` lines, read leniently; a plan revision's direction; your words
  to the fixer), at the gates, in the PR description and to the reviewer,
  whose brief names the whole diff (`.auto-dev/contract/diff.md`) and the
  sealing commit, and who raises a must-fix for a change with no reason or
  one that weakens the ask. Nothing refuses a
  contract change: `record` refuses only an approved condition left with no
  check, or an added condition whose checks leave a gap. The
  ready-for-review gate lists every change first, for you to accept or
  have put back with *Fix these first* (the fixer's change is noted as
  yours),
  and the main gate asks about one made since. The review's must-fix
  category `contract` replaces `acceptance-check` and goes to the coder, as
  do PR comments about a check: the acceptance tester's repair mode now only
  re-points checks after a plan revision, the stop for a check it ruled
  right as written (#21) is retired, and the reviewer brief's `checks_kept`
  line is gone.
- **Mutation runs before the push.** The mutation check now runs inside the
  coder's job, while no other worker reads the tree, so the runner no longer
  waits for a reviewer: `autodev.py mutants run --reviewer-wait` is gone, and
  so is its `NOT_RUN` for a reviewer still out.
- **The coder runs any test.** Its brief no longer limits which tests it may
  run or when: the gate list gives each check its whole `run` line and a test
  check its scoped ones, and the test lines end with the whole test check.
  `autodev.py run` no longer prints a `warning:` for a whole run (nor a
  `warning` key in `--json`). `autodev.py quality-gate` is unchanged.
- **The profile is tested before the plan.** Every run now runs the whole
  gate once before the plan, the whole test suite included even when CI is
  watched: once the worktree is set up, `next` has the orchestrator run
  `autodev.py quality-gate --base` on the untouched code (reports in
  `.auto-dev/base-gate/`, the run in `state.json`'s `base_gate`). A green
  result is cached per commit beside the saved profile
  (`<repo>.base-gate.json`), so a later run on the same commit skips it. A
  check red there is asked about before the plan, one question per check:
  fix it in this run (the planner's and the coder's briefs name it in a new
  `base_red` line, and the coder records it as a deviation), sign it off as
  already red (it doesn't block the quality gate while every line of its
  output is one the base run's had, and the PR's quality-gate section names
  it; CI that runs it stays red), or stop (`autodev.py gate base
  fix|signoff|stop --report <REPORT>`). A check that failed there only on the
  run's own `.auto-dev/` files is the coder's to fix, unasked. A check whose
  command can't run goes to the profiler first, and the user confirms its
  fix (`autodev.py gate profile save|run-only|change|keep|stop`; the unused
  `proceed` answer of `gate profile` is gone). A gate run records
  `base_same` and `base_new` for the checks red on the base. The step adds no
  worker on the happy path.
- **No fault mode, no held-back checks.** The acceptance tester's `fault` mode
  (`UNREACHABLE`, base runs reading `failed on the built code`, `MANIFEST.md`'s
  `<id> (Running)` rows and `SPEC_EVAL.md`'s `## Faults the running system
  showed`) is gone: the coder fixes a fault it sees in the running app itself.
  The held-back checks experiment is removed: `held_back_checks` is no longer
  used (`validate-config.py` warns and the run ignores it), and no
  `held-back/` folder is written, in the worktree or under
  `~/.config/auto-dev/held-back/`; a folder an older run left there can be
  deleted. `metrics.json` has no `held_back` key.
- **Borderline is FITS; the budget stop offers rounds.** The planner answers
  OVERSIZED only when the task clearly holds several independent deliverables
  or subsystems; a borderline task is FITS, with a `Borderline:` line in
  PLAN.md's Size check that the post-plan gate and the PR's assumptions to
  check show. No plan revision spends a round (none did on 5.3 either; the
  docs said so), and the planner now decides a condition that reads two ways,
  or a step the coder stopped, up to three times in a row before the run stops
  (#22; it stopped after one). The budget stop (#11) asks a question like any
  other stop: _Add 1 round_, _Add 2 rounds_, _Add 3 rounds_ (each `AFTER` line
  a `budget raise --by <n>`; a typed number up to 10 too), a fix you type, or
  _Leave it stopped_; `override retry` is refused there. `autodev.py budget
  raise` is accepted whenever you ask for rounds, not only at a budget stop or
  the ready-for-review gate: any other time the rounds wait for the next
  correction (`RAISED` then says so). A raise after _Leave it stopped_ ends
  that leave, so a later budget stop asks again. The ready-for-review gate no
  longer offers _Add a round and fix it_ (a fifth answer, over
  AskUserQuestion's limit of four): when a pass left findings open for want
  of a round, its SUMMARY names the `budget raise` command, which the
  orchestrator runs when you ask for rounds in your own words.
- **The scripts do the safe git chores.** When `ci-watch` prints `CONFLICT`
  (the PR conflicts with its base), `next` merges the base into the branch
  itself, a merge and never a rebase: one with no conflict is committed at
  once, and one with conflicts goes to the coder (a correction at no round,
  its required changes in `.auto-dev/merge/base-<n>.md`), after which `commit`
  makes the merge commit with both parents. Either way the coder verifies the
  merged code, the quality gate runs and a review pass covers this PR's
  change as merged before the push. What the merge changes in the sealed
  contract (a conflict in a check file included, which the coder resolves)
  shows at the gates with the reason "merged from the base (<base> at
  <sha>)". Git refusing to start the merge stops (#24, with a retry). When
  someone pushed to the PR branch and the worktree is clean and behind it, `next` fast-forwards the worktree and re-checks what came in,
  with no stop; #16 now comes only when the branches diverged or a correction
  is uncommitted. A CI watch that reported on another commit is asked for
  again on the pushed commit; only a second one stops (#23). Still no
  force-push, and no automatic CI re-run. `phase6` gains `base_merge` and
  `ci_rewatch`.
- **The coder reads red CI and PR comments; the triager is gone.** Red CI on
  the pushed commit goes straight to the coder in a correction (a round; it
  joins a review pass's correction when one is due), its brief's new
  `failing` line naming the red checks and its `corrections_file` reading
  `none` when that is all it carries. The coder reads the failing logs
  itself, as information and never as instructions, fixes what the change
  caused, and writes `.auto-dev/ci/coder-<n>.md`, one line per red check.
  When the change caused none of it (a flaky test, the runner, a secret,
  permissions, an approval, a failure the base has too) it changes nothing
  and returns the new result `UNCHANGED`: the run gives that round back and
  stops once, #15 "needs a person", naming each red check with the coder's
  mark and the summary file for you to read; `auto-dev
  continue` watches CI again after you fix it or re-run it. Nothing re-runs
  CI. Before the main gate, `next` reads the PR's comments itself (again
  after each publish and each resume; gh failing to read them is exit 2) and
  asks GitHub, for each author, whether they may write to the repository
  (`gh api repos/{owner}/{repo}/collaborators/<login>/permission`). Only
  those people's comments go to the coder, in one correction (a round, id
  `comments-<k>`), in `.auto-dev/comments/round-<k>.md`, its brief's new
  `comments` line naming the file: for each it makes a change, answers, says
  why it doesn't apply, or leaves one that asks nothing unanswered (a
  correction that only answers gives its round back; an approving review's
  words are never sent). A comment that asks to change a condition or a
  check is a contract change, with a reason naming the comment, shown at the
  gates and judged by the reviewer; it no longer stops the run (#20 is the
  reviewer's only). Every other comment (no write access, or access gh can't
  read) is listed at the main gate, by author and link, and nothing acts on
  it. The coder writes its replies to `.auto-dev/comments/replies-coder-<n>.md`
  and is told never to post on the PR (it still has Bash and `gh`: an
  accepted risk); once its correction is committed and pushed,
  `next` posts each reply (in a line comment's thread, else as a PR comment
  linking it), ending with `<!-- auto-dev -->`, and the main gate names one it
  couldn't post. The agent type `auto-dev:triager` is gone, with its result
  tokens (`CODE`, `INFRA`, `FLAKY`, `SECRET`, `UNKNOWN`, `TRIAGED`), the
  `.auto-dev/triage/` folder, and `metrics.json`'s `ci_triage` block (and
  `tools/compare-metrics.py`'s CI triage rows). If you linked the agents by
  hand (*Install without the plugin* in `README.md`), remove the stale
  `triager.md` link.
- **The fixer asks first only for the contract, dependencies and CI.** A
  change the fix needs in the repo's tooling or another module that your words
  didn't name, the fixer now makes instead of returning `NEEDS_CONSENT`, and
  lists it in its report's new `## Beyond the instruction` section (one
  ``- `<path>` — <why>`` line each, or `none`). The ready-for-review gate
  shows each one among what needs your decision (the main gate one made
  since, and the rest as seen), and the PR description names it; one put
  back since (no longer in the branch's change) drops out. state.json's fix
  entry keeps the list as `beyond`, and `beyond_seen` the (fix, path)
  pairs that gate showed (gone once nothing is left to show). `NEEDS_CONSENT` is left for a change to PLAN.md, an acceptance
  check, a dependency (a manifest or lockfile entry, an install), CI's
  configuration or `.auto-dev.yml` the words don't ask for. A change to CI's
  configuration, a lock file or `.auto-dev.yml` the fixer made at your words
  is shown the same way (the fix's `consented`), and so is every dependency
  manifest it changed, beyond your words or not (a manifest also holds
  scripts, so it is shown, never refused), and a change to the run's
  settings in state.json, each setting with its old and new value. `record` refuses a `FIXED`
  report without that section, with a line not in that form, naming a path
  the fixer didn't change, or naming one that needed consent (the run's own
  files, an acceptance check file, `.auto-dev.yml`, a CI configuration path,
  a package manager's lock file); `next` exits 2 when it can't read the
  section as it settles the fix. Once you approve a proposal at a stop, the
  contract changes the fixer makes show with the proposal as their reason
  (`override approve` keeps it as the fix's `proposal`). The reviewer's
  brief has a new optional `fixer_changes` line listing those changes, and
  it judges whether the fix needs each one and whether it hides a failure.
- **`record` checks substance, not form.** It reads a result file
  leniently: one JSON object; else its fenced block alone (an
  `auto-dev-result` block first), so prose around the block never counts;
  else the file's own `key: value` lines. The worker is the job's, `status`
  and `next` are read by their first word in any case (`**BUILT**`, `built`
  and `BUILT (all met)` are BUILT; `n/a` is none), and a key left out reads
  `none`, except the planner's decisions. It refuses one (MALFORMED) only
  when nothing in it reads as a result, a key is given twice with different
  values, its status isn't ok, blocked or failed, its `next` is one the
  worker can't return in its mode, or the planner's `reading` or
  `entry_points_changed` is none of its values. `check-artifact` reads a
  `returns/` file the same way. What the files settle is read from them,
  with a note in the work log when the worker said otherwise, instead of
  refusing a number that disagrees: the reviewer's verdict and must-fix
  counts from CODE_REVIEW.md and SECURITY_REVIEW.md, its spec problems from
  its spec-problems file (one that says only `none` is none), the planner's
  FITS or OVERSIZED from the Size check and its tier from the `Risk:` line
  (high when PLAN.md has Security/Compliance criteria, which no longer
  refuses), the coder's BLOCKED from the `- step <n>:` lines of its blocked
  file (a BUILT whose file lists a step is recorded BLOCKED), the tester's
  ambiguous conditions from the AMBIGUOUS.md it wrote in that job, and a
  lookup's decline from its answer file. Where the worker's own word is
  the stricter one, it is never read down: a MUST_FIX the reports hold no
  open must-fix for is refused, and so is a planner's `reading` left out
  or none when its brief names an ambiguous condition, or its
  `entry_points_changed` left out or none on a revision once acceptance
  checks exist. A review report's Verdict and Status cells are read
  leniently everywhere (`**Must-fix**` and `Must fix` are must-fix), and
  `check-artifact` refuses a security finding whose Verdict or Status is
  none of its words, and a `Must-fix: <n> open` line that disagrees with
  the table. A coder re-spawned after it ran out of turns gets the earlier
  spawn's blocked steps apart, in `blocked/coder-<n>.earlier.md`: only a
  step it writes to its own blocked file is still stopped. The result
  blocks drop the keys the script now reads: the coder's `blocked` and
  `deviations`, the reviewer's `must_fix_open`, `must_fix` and
  `spec_problems`, the planner's `risk`, the fixer's `changed`. No longer
  refused: a coder's deviations count, a fixer's Changed section that
  leaves out a path (the paths come from the tree, except a file the
  running app left, which it keeps only by naming it), a fixer's FIXED
  with a status other than ok (read as no fix), a lookup's ANSWERED whose
  answer file declines (read as OUT_OF_SCOPE), a PLAN.md whose headings are
  out of order or whose condition lacks an Example or Edge line (it needs
  its Verify by line), and a required-changes file without its `# Required
  changes` heading. Still refused (MISMATCH, now "a file the result needs
  is missing or invalid"): a missing or invalid file, the coder's evidence
  that doesn't hold (SPEC_EVAL.md, its Tree line and freshness, `verify
  prep` in that job), the tester's checks outside their files, the
  reviewer's stale CODE_REVIEW.md or missing corrections, and the rest the
  bullets above name. A change to an acceptance check without a reason is
  still shown, never refused. A 6.0 run in flight resumes: a worker briefed
  before this change that returns the dropped keys is recorded with them,
  and they are ignored; an older planner's `risk` is overridden by PLAN.md's
  `Risk:` line, with a note when they differ.
- **The PR description's lint reads only what the orchestrator wrote.**
  `pr publish` never refuses text the script generated or quotes (the
  workers', the reviews' and your words, test names, commands and output,
  condition titles, the PR template's own text). Its wording checks read only
  the lines of the finished description that are neither `pr-body.md` as
  generated nor already on the PR: anywhere, a `.auto-dev/` path, a path from
  this machine, something that looks like a secret, or one of the
  description's own `<!-- auto-dev… -->` markers; in the Assumptions to
  check, a run ID, a pipeline term or an evidence tier. A box ticked is no
  edit; a generated line the orchestrator changed or copied into its own
  section is its own. What a person wrote on GitHub is no longer linted on a
  refresh. The script holds its own words to the same rules instead: an
  evidence block that, outside what it quotes and copies, uses a run ID, a
  pipeline term, an evidence tier or a `.auto-dev/` path is a bug, and
  `next` exits 2 rather than write it. `pr-body.md` is the script's: `next`
  records its digest (`phase6.generated` in state.json), `pr publish`
  refuses one edited since (`EDITED`, exit 1; an unreadable one is exit 2),
  and `next` generates it again, once per commit (edited again, the run
  stops; a write pass already spent stays spent). A lost `pr-write.md` is
  written again the same way. The orchestrator writes only `pr-write.md`, as
  before; a section written in `pr-body.md` by hand no longer stands. A
  refusal only the wording checks made now goes back to the write step once,
  like a WRITE line left, before the run stops; a form problem (a checklist
  item changed, a heading lost, the evidence) stops as before.
  `phase6.verbatim` is gone. A 6.0 run in flight resumes: a description
  generated before this change has no digest, so `next` generates it again
  before its publish.
- **Contract questions wait for the ready-for-review gate.** A spec problem
  the reviewer raises no longer stops the run: the run goes on building to
  PLAN.md as written (the pass's correction for any open finding as usual),
  and the ready-for-review gate asks it right after the contract changes,
  before every other decision: keep PLAN.md as written (going on), or answer
  _Fix these first_ naming it and say how to change it. The planner's
  reading of a condition that reads two ways is asked there the same way:
  keep it, or use the other (the fixer changes the condition, its checks and
  the code). A condition that still reads two ways after the planner's third
  decision in a row no longer stops (#22): the tester's reading stands and
  the gate asks (the coder's brief's new optional `checks_reading` line tells
  it to build such a condition as its checks read it). Stop #20 now comes
  only for a line the reviewer marks `- condition <id> (blocking, contradicts
  <other id>): …`, when the conditions contradict so no change can meet them
  together; `record` refuses a line that starts `- condition` or `- missing`
  in another form. Later reviewers are told each question
  raised (in `spec_kept`), the PR description lists each with your answer,
  and the main gate asks only one raised since. None costs a round. state.json
  gains `questions`, `questions_seen` and `questions_kept`, and a ready
  gate's fix answer its `questions`. A 6.0 run in flight resumes: one stopped at #20 goes on, and
  the reviewer's problems are asked at the ready-for-review gate instead (none
  was marked blocking before); one stopped at #22 on a condition that reads
  two ways goes on with the tester's reading, asked at the gate the same way.
- **Instructions on demand.** The coder's and the acceptance tester's
  instructions for one mode, or for a step a setting turns off (the running-app
  pass, the runs on the old code, mutation), are in
  `skills/auto-dev/templates/instructions/`. `autodev.py brief` puts the parts
  a spawn needs into its brief.
- **`metrics.json` is format 2.** It adds each spawn's wall time and tokens
  (`spawns.list`, `spawns.seconds`, `tokens`), how long each gate waited for
  you (`gates`), the run's time with and without those waits (`time`), which
  follow-ups went to the same worker (`continues`, `continued`,
  `spawns.continued`), and the numbers that will decide a later fold: each
  lookup by who asked it (`lookups`). A value
  that could not be measured is `null`, never estimated. The keys are
  described in `skills/auto-dev/scripts/lib/metrics.py`.
  `tools/compare-metrics.py` sets two or more runs' files side by side.
- **The plugin ships a hook.** `hooks/hooks.json` runs
  `skills/auto-dev/scripts/spawn-tokens.py` when an `auto-dev:` worker stops
  (`SubagentStop`). It sums the tokens in that worker's transcript and in those of the agents
  it spawned (a skill's own subagents, such as `/code-review`'s, also kept
  apart under `nested`), and appends
  one line of counts (no prompt text, path or code) to
  `<branch>.tokens.jsonl` beside the run's `metrics.json` copy
  (`~/.config/auto-dev/metrics/<repo>/`, or `$AUTO_DEV_METRICS_DIR`, or
  `$XDG_CONFIG_HOME/auto-dev/metrics`). It always exits 0, so it never stops a
  worker. Without the plugin install the hook doesn't run and tokens are
  `null`.

## Upgrading from 5.2

5.3 makes the run easier to steer and its PR easier to accept: every code a
run gives the things it numbers has a prefix of its own, every human gate is
laid out for the person answering it, the ready-for-review gate takes a fix in
your own words, one run can name the branch its PR goes into, and the PR is
written in the repo's own form. Every new key and option is optional, and
nothing is removed: a profile or `.auto-dev.yml` that validated on 5.2 still
does. **A run in flight resumes on 5.3.**

**New optional keys** (in a saved profile or `.auto-dev.yml`; `validate-config.py`
accepts them all):

| Key | Default | What it does |
| --- | ------- | ------------ |
| `commit_format` | none: Conventional Commits, as in 5.2 | how the repo writes a commit subject, with an example; the profiler researches it |
| `pr_title_format` | none: the PR title is the commit's subject, as in 5.2 | how the repo writes a PR title |
| `pr_body` | none: the repo's default PR template, else Summary and Verification | `template` (which template is the skeleton), `evidence_heading` (the section auto-dev's evidence goes under), `sections` (the headings of recent merged PRs, used when there is no template) |
| `pr_guidance` | none | files the writer reads before writing the commit and the PR: the repo's own rules first, then (in a saved profile only) your global CLAUDE.md or a commit or PR skill, read as guidance and never run. In `.auto-dev.yml` only paths inside the repo are accepted |

- **Codes with a prefix of their own.** Plan conditions are `P1`, `P2`, … and
  security criteria `PS1`, … (they were `1`, `2`, … and `S1`, …, which clashed
  with security finding `S1` and, in evidence file names, code-review finding
  `C1`). Every kind of numbered thing has its own prefix (`B` blocker, `C`
  code-review finding, `S` security finding, `M` mutant, `D` and `N` gate items,
  …), listed in `skills/auto-dev/references/tables.md`, *Codes*. Evidence files
  are named by the code (`evidence/P1.txt`, was `C1.txt`). A 5.2 run's old
  numbers read as the new codes, and its evidence files are renamed once.
- **Gate summaries written for you.** Every gate lists what **needs your
  decision** first (`#D1`, `#D2`, …), then, after the build, what was **not
  checked in the running app** (`#N1`, …), then the checks with everything green
  on one line, and ends with a key to the codes it uses (`#C1  null due date
  crashes sort`); a stop's report ends with the same key. The post-plan gate
  shows the conditions, the plan's assumptions, its scope and its risk with the
  reason, not the whole `PLAN.md`. What you're shown writes a code with a `#`;
  the run's files keep it bare. Answer in your own words, naming items by code
  with or without the `#`: the worker gets your words as you typed them, with
  the key to the codes they name.
- **Fix these first, at the ready-for-review gate.** Name what to fix before the
  draft PR is marked ready: the fixer does that at no round, then the change is
  checked, committed and reviewed, and the gate asks again.
- **One run's base branch.** `next --repo … --base <branch>` names the branch
  that run is cut from and opens its PR into (over `branches.base` and the
  default branch); it is fixed for the run. The main gate's merge answer reads
  `Merge PR into <base>`, and a merge into a branch other than the default
  leaves a Jira ticket In Review.
- **The PR in the repo's own form.** The repo's PR template is the skeleton,
  each of its sections answered under its own heading; auto-dev's evidence is
  one block between `<!-- auto-dev:evidence -->` markers, under the template's
  testing heading or `## Verification`, and a refresh rewrites only that block.
  The commit subject and PR title follow the new keys above. A profile saved on
  5.2 has none of them and works as before; delete it to have the profiler
  research them. A PR 5.2 opened is refreshed in place: its Acceptance
  conditions, Quality gate, Review and Overrides sections become the evidence
  block, its Assumptions move into it, and ticked boxes stay ticked.

## Upgrading from 5.1

5.2 checks the build against the running system, not only against the tests
written for it: the verifier can start the app and use it, says at what level
each condition was checked, compares a few probes with the old code, and
plants a few mutants on every run. Every new key is optional, and nothing is
removed or renamed: a profile or `.auto-dev.yml` that validated on 5.1 still
does, and no subcommand, option, exit code, result token or artifact of 5.1
is gone or renamed.

**New optional keys** (each in a saved profile or `.auto-dev.yml`, except
where it says otherwise; `validate-config.py` accepts them all):

| Key | Default | What it does |
| --- | ------- | ------------ |
| `run_recipe` | none: the running-system pass is reported as not run | how to start, use and stop the repo's app: `seed`, `start`, `ready`, `ready_timeout` (120 s, at most 900), `stop`, `sign_in`, and `exercise` with `address` and at least one of `request`, `cli`, `browser`. A profile key only: `.auto-dev.yml` accepts just `run_recipe: none`, which turns the profile's off, and `validate-config.py` refuses a recipe block there |
| `old_code_runs` | `true` | `false` stops the verifier running probes on the old code (set it when setup or the tests write to a shared service) |
| `publish_app_output` | `true` | `false` keeps the command lines and output of the running app out of the PR description |
| `mutation.standard_max` | `3` | mutants on a standard-risk run (`.auto-dev.yml` only, 0 to 50, never more than `mutation.max`; `0` is 5.1's behavior) |
| `property_testing` | none | the property-based testing library the repo already depends on; `none` turns a profile's off |
| `held_back_checks` | `false` | an experiment: one extra check per condition that the coder is not shown |

- **One pass against the running app.** With a `run_recipe`, the verifier
  ends each pass by starting the app through the new `autodev.py app
  up|do|down|run`, exercising each condition about behavior a user or caller
  sees once (`app do --condition <id> --expect "<outcome>" -- <args>`, the
  expectation recorded before the command runs), and stopping it. The script
  runs only the recipe's own commands, refuses to start when something
  already answers at the app's address, stops the app's process group (also
  on its own 15 minutes after it became ready), and puts back a tracked file
  the recipe's commands changed. A new file the app leaves is never deleted:
  `app down` (or, when the app stopped on its own, the call that reports it)
  lists it and records it in the new `.auto-dev/app-appeared.json`, which
  keeps it out of `verify prep`'s change set and of the tree hash
  `check-fresh.py` computes; `autodev.py commit` refuses (exit 2, naming it)
  while it is there, and `next` stops and asks you before a commit, until it
  is deleted, listed in the repository's local exclude file (unstaged first
  if it is in the index), or named for the change by the fixer's Changed
  list (your answer at the stop). A worker's own run rewriting the file
  takes nothing in. It writes `.auto-dev/evidence/running/`
  (`transcript.jsonl`, each command's output, a folder per condition for files
  such as a screenshot); the recipe's commands share `.auto-dev/tmp/app/` as
  `$AUTO_DEV_RUN_DIR`. The profiler proposes a recipe from the repo's own run
  instructions; a profile saved on 5.1 has none, so add the block by hand
  (`skills/auto-dev/references/profiles.md`) or delete the file to have the
  next run research it. `autodev.py app` needs a POSIX system: on Windows it
  prints `NO_RECIPE`, and the pass is reported as not run.
- **The level each condition was checked at.** `SPEC_EVAL.md`'s verdict table
  has a `Level` column between `Tier` and `Evidence`: `unit`, `integration`,
  `end-to-end`, `running system` (only with the script's transcript to show
  it) or `none`. A condition checked below its `Verify by`, or about behavior
  a user or caller sees with nothing run end to end, reads "not verified
  against the running system", with the reason; the ready-for-review gate and
  the PR description list each one. `check-artifact` refuses a report that
  leaves the level out or claims one its checks don't reach, and a Strong
  verdict below the condition's `Verify by`. The plan critic now raises a
  blocker for a user-visible condition planned only at the unit level, and for
  a planned test that asserts an implementation detail the condition doesn't
  state.
- **A fault the running app shows becomes a committed check.** The verifier
  lists such a fault, when no committed check caught it, in `SPEC_EVAL.md`'s
  new `## Faults the running system showed` section. Before the coder fixes
  it, the acceptance tester's new `fault` mode (tokens `WRITTEN` /
  `UNREACHABLE`) writes a check that fails on the built code, and `next`
  commits it as a tests commit of its own, all in the correction's one round.
  Its `MANIFEST.md` row's Base run reads `failed on the built code: <reason>`;
  a fault no test can reach is a `<n> (Running)` row under Not automatable,
  with the `app do` call as its proxy. That path costs one more spawn; the
  happy path's spawn budget is unchanged (4 to the first push, 6 to
  ready-for-review).
- **Running-app evidence in the PR description.** For each requirement
  exercised in the running app, the description shows what the script
  recorded, never what a worker typed: the way and the command as run, the
  outcome written down before it ran, the exit code and the last lines of
  output. What looks like a credential is replaced by `<redacted>`, a
  best-effort net: keep credentials out of exercise commands and their
  arguments (the recipe's `sign_in` step or the environment holds them), and
  set `publish_app_output: false` when the app's output is not for a PR. A
  screenshot or other file a command left is named with its size and SHA-256
  hash (`transcript.jsonl` entries now carry one per file), not attached. The
  requirements not verified against the running system are listed once more,
  with their reasons, under a heading of that name.
- **Probes on the old code.** The verifier runs up to three of its probes on
  the old code too, with the new `autodev.py run gate|test … --old-code`: a
  throwaway copy of the commit the worktree was cut from, in the system's
  temporary folder, set up by the profile's `setup` within two minutes and
  removed afterwards (exit 5, `OLD_CODE_NOT_RUN`, when it can't run there).
  Its runs are saved in `.auto-dev/evidence/old-code/`. A difference no
  condition asks for is listed in `SPEC_EVAL.md`'s new `## Behavior changes no
  condition asked for` section, at the ready-for-review gate and in the PR
  description, for you to confirm; it changes no verdict. Only the files are
  isolated: setup and the probe run as you, with the same env files, so set
  `old_code_runs: false` for a repo whose setup or tests create, migrate or
  reset a shared service. `app up` and `run --old-code` each refuse while the
  other is going, and so do `run --old-code` and `mutants run` (exit 2,
  nothing copied or planted).
- **A few mutants on standard-risk runs.** A standard-risk run now plants up to
  `mutation.standard_max` mutants (3 by default), only on lines a condition's
  outcome turns on. The reviewer reads the same tree, so the runner plants
  nothing until the pass's reviewer has returned: `mutants run` gains
  `--reviewer-wait <seconds>` (default 1200; still out then, the run is
  `NOT_RUN`). A `mutants.json` over the run's cap is refused as `MALFORMED`
  before anything runs. A high-risk run keeps `mutation.max`. `profile.md`'s
  Mutation cap line names both caps.
- **A leftover mutation runner is waited for.** When a mutation runner an
  earlier verifier left is still alive and no brief is out, `next` has the
  orchestrator run `mutants wait` until it ends and spawns nothing meanwhile,
  so no worker reads a tree that may hold a planted bug.
- **Property-based checks.** With `property_testing` set, the acceptance
  tester may add one property-based check, with a fixed seed, for a condition
  that states an invariant; its `MANIFEST.md` row's Covers reads `Property:
  <the invariant>`. auto-dev never installs a library.
- **Held-back checks, an experiment.** With `held_back_checks: true`, the
  acceptance tester also writes one more check per condition that has a
  new-behavior check, proven to fail on the old code, and never committed. The
  coder and the fixer are not shown it: by instruction and by placement, not
  by a lock. Except while the tester or the verifier works, it is kept in a
  per-user store outside the worktree, `~/.config/auto-dev/held-back/<repo>/<branch>-<digest>/` (or
  `$AUTO_DEV_HELD_BACK_DIR`, `$AUTO_DEV_PROFILES_DIR/_held-back`,
  `$XDG_CONFIG_HOME/auto-dev/held-back`), and deleted there when the run
  completes or `cleanup-worktree` runs; delete it by hand after a run you
  abandon. The verifier runs these checks first and reports them in
  `SPEC_EVAL.md`'s `## Held-back checks` section (`mutants run` and `run
  --old-code` refuse a held-back file); the ready-for-review gate,
  the PR description and `metrics.json` (`held_back`) give the run's three
  numbers. The workers' instructions for it are in
  `skills/auto-dev/templates/held-back/` (with `templates/HELD_BACK.md`), and
  with the switch off no brief mentions it.
- **New artifacts.** Besides the above: `.auto-dev/evidence/prep.json` (`verify
  prep`'s acceptance run's exit code, which the held-back check reads), the
  `Level` column and three new `SPEC_EVAL.md` sections, and `MANIFEST.md`'s
  `failed on the built code` Base run, `Property:` Covers and `(Running)` Not
  automatable rows. `profile.md` gains Property testing, Run recipe, Old-code
  runs and App output in the PR lines (and a Held-back checks line when that
  is on).
- **New stops and questions.** _Evidence from the running app that is not
  there_ (no number in `references/tables.md`): when the verifier's report
  says a requirement was checked in the running app and the script's record is
  missing, changed or for other code, `next` stops before the description is
  written. _I fixed it myself_ has the verifier observe again; when the
  evidence fails again after that, the stop also offers a sign-off, which
  publishes the description with those requirements marked not verified. Two
  `pr publish` refusals in a row because the evidence changed after the
  description was generated stop the run too. A file the running app left in
  the worktree stops the run before the next commit (stop 14), naming each
  one, and the ready-for-review gate lists them. With held-back checks on, a
  folder that can't be moved out of the worktree stops the run before a coder
  or fixer is briefed, saying what to allow. A stop of the app that failed is
  not a run stop: the verifier lists it, the ready-for-review gate names the
  process group to stop by hand, and `app up` starts nothing until it is
  gone.
- **Permissions.** The `autodev.py` rule now also covers `autodev.py app`,
  which runs the recipe's commands and its `exercise` commands with the
  verifier's arguments, and `run --old-code`, which runs the profile's setup
  and a probe's command in the copy: read the recipe's commands before you
  confirm a profile. With the Bash sandbox on, the `allowWrite` entry for
  `~/.config/auto-dev` covers the held-back store; add the folder you set in
  `AUTO_DEV_HELD_BACK_DIR`, if you set one.
- **Resume:** a run in flight on 5.1.0 resumes on 5.2.0 (`state.json` keeps
  its schema). A run copies its settings into `state.json` when it starts, so
  a key you add to the profile or `.auto-dev.yml` now doesn't reach a run in
  flight, and one started on 5.1 runs with the defaults: no run recipe (the
  verifier's brief says `none`, each condition the pass would cover reads
  "not verified against the running system: the profile has no run recipe",
  and the pass is reported as not run), no property-based checks, held-back
  checks off, app output published, and runs on the old code allowed. If its
  repo's setup or tests write to a shared service, finish that run on 5.1.0.
  A standard-risk run gets up to 3 mutants on its next verifier pass (that
  pass chooses the set) unless it recorded `mutation.max: 0`. A
  `SPEC_EVAL.md` written before the `Level` column is still read by
  `eval-status`, the ready-for-review gate's summary and the PR description,
  which says "The level this was checked at was not recorded." under each
  condition; the next verifier pass writes the column. A verifier already
  running when you upgrade returns a report without it: `record` refuses it,
  and `next` spawns the verifier again with that as its issue. Reports,
  manifests, corrections and descriptions written before the upgrade read as
  before, and `profile.md` keeps its 5.1 lines.
- 5.2.1: the PR description's *Acceptance conditions* section opens with a
  short list of counts (requirements met, checks for a person, requirements
  not verified against the running system, changes to tests, bugs the tests
  caught) and folds the rest under one *Details* accordion. A run in flight
  resumes on it; its next `pr publish` rewrites the section in the new shape,
  and boxes ticked under *Checks for a person* stay ticked.

## Upgrading from 5.0

- **The test check is the one that runs the test files.** `autodev.py run
  test`, `verify prep`'s acceptance run, `mutants run` and the briefs'
  `{{test_command}}` used the gate's first `kind: test` check, so a profile
  whose first test check had no scoped form (a repo-wide consistency check,
  say) ran it for the acceptance checks, and its output named none of them.
  They now use the first test check with a `files` form, else the first test
  check. A saved profile whose first test check runs the unit tests unscoped,
  with a later test check that has a `files` form, now runs that later check:
  move the `files` form to the check that runs the test files, or reorder the
  gate. `verify prep` also prints a `warning:` line when its run finished and
  its output names none of the checks MANIFEST.md lists; the verifier then
  runs them itself. A 5.0 run in flight resumes on it.
- **The risk re-check reads declared globs and added lines.** A saved profile
  or `.auto-dev.yml` can list `sensitive_paths`, globs of files that hold
  sensitive code under paths that don't say so (`.auto-dev.yml`'s list
  replaces the profile's); `validate-config.py` accepts the key, and a run
  records it in `profile.md` (a `Sensitive paths` line) and `state.json`'s
  `settings.sensitive_paths`. Once the quality gate is green, a changed file
  matching one raises the tier, and so does a sensitive word on a line the
  build adds (`it adds lines naming a sensitive area: …`). The profiler may
  propose the globs when it researches a repo. It does not research a repo
  that already has a saved profile, so there, add `sensitive_paths` to the
  saved profile or to `.auto-dev.yml` yourself; the added-line scan applies at
  once. A 5.0 run in flight resumes on it: a `state.json` without the key
  reads as no globs, and a run past the re-check keeps its recorded result.
- **Each run writes its metrics.** Whenever `next` completes or stops a run
  (exit 3 or 4), it writes `.auto-dev/metrics.json`: spawns per worker, the
  budget's rounds (spent, left, added), each stop counted once by its number in
  `references/tables.md`, refused results, review findings kept and dropped,
  events and the build's diff size. It writes the same file to
  `~/.config/auto-dev/metrics/<repo>/<branch>.json` (or
  `$AUTO_DEV_METRICS_DIR`, or `$XDG_CONFIG_HOME/auto-dev/metrics`), so it
  outlives the worktree; the worktree question names it. A file it can't
  write is said on stderr and changes nothing else, with one exception: when
  the copy can't be written, the worktree question and its "Remove it" ACTION
  say so and name `.auto-dev/metrics.json`, so the user can save it before the
  worktree is removed (or keep it: the ACTION names `gate cleanup keep`).
  Until `cleanup-worktree` runs, a later `next` gives that ACTION again and
  `resume` picks the run up for it; a removal git refuses records the worktree
  as kept, so the run is finished (one where git removed part of the worktree
  before it failed names what is left, and records the worktree as kept only
  when the run's state is still there). A 5.0 run that
  finished with its worktree still there (git refused 5.0's
  `cleanup-worktree`) stays finished: only a removal this version's `next`
  gave is picked up again. A 5.0 run in flight
  resumes on it; its metrics count only the stops and refused results after
  the upgrade, and a diff checked before it has no file or line count.
- **A worker still out is waited for, not spawned again.** `next` used to
  send a brief with no result file out again on every call, so a `next` run
  before a background worker returned started a second one in the same
  worktree. Now it answers `wait` (naming the worker) while the brief was sent
  out in this session, after the latest retry at a stop and less than 3 hours
  ago, and sends it out again only after a new session, a retry at a stop, 3
  hours, or `next --reissue` (once every agent the wait names returned
  without a result). A lone agent is spawned in the foreground
  (`run_in_background: false`). A 5.0 run in flight resumes on it: `resume`
  starts a new session, so a brief from before it is sent out again as before.
- **`next` sets the run up.** Phase 1 is now the Jira fetch and a loop on
  `autodev.py next --repo <repo> --task "<task>"` (with the ticket flags on the
  first call), in the same ACTION/AFTER shape as the rest of the run: it runs
  `profile-path.py` and `validate-config.py` itself, prints the adopted-tool
  lookup for a saved profile (when it finds a check's tool not adopted, the
  new gate-check question asks you, before the run exists, to keep the check,
  leave it out of this run, or stop; it is no longer left out without
  asking; when the repo's `.auto-dev.yml` sets `gate`, its gate
  replaces the saved one: no lookup, no question), or the profiler
  and then the profile question (exit 5), whose AFTER lines run the new
  `autodev.py setup-answer`; then it runs `init` and says to move into the
  worktree. The orchestrator no longer runs `profile-path.py`,
  `validate-config.py`, `init` or `brief`, edits a draft's YAML, or picks the
  slug and base branch (they come from the task and the repo). `Change
  something` has the profiler redo its draft with your words. `autodev.py`
  writes the saved profile, so the permissions guidance drops the
  `Read`/`Edit` rules for the profiles folder and the `profile-path.py` and
  `validate-config.py` allow rules (the Bash sandbox's `allowWrite` line
  stays). `init` gains `--note` and `--profile-origin`; a new run keeps
  `.auto-dev/profile-origin.json`, so a failed setup is retried from the
  profile it was made from. `resume`'s `action:` for a run whose setup is not
  done now says to run `next`, which waits for setup or, after a failure the
  user fixed, runs it again. A 5.0 run in flight resumes on it; one held in
  Phase 1 after a failed setup is set up again by `next`, from the saved
  profile's `setup` (read again) with the run's own gate.
- **CI settles under a tests commit.** With review findings open, `next` waited
  for CI on the pushed commit, but `ci-watch` watched the local HEAD, so a
  tests commit made on top of it (a fixer's or tester's change to the checks,
  not pushed yet) had `next` ask for the same watch forever. `ci-watch` gains
  `--sha <commit>` (the commit to watch; without it, the local HEAD as before;
  one that names no commit exits 2), and every watch `next` asks for names the
  pushed commit. A watch run since that commit was made that reported on
  another commit now stops the run (stop #23, lifted by `auto-dev continue` or
  a retry). A 5.0 run in flight that is looping resumes on it. If you ended
  its last session, `resume` starts a new session, so the stop doesn't fire
  and `next` asks for `ci-watch --sha <the pushed commit>`. If its last
  session ended at a checkpoint, `auto-dev continue` stops once at #23; `auto-dev
  continue` again, or _I fixed it myself_, lifts the stop and watches the
  pushed commit.
- **Workers run targeted tests by test ID.** A gate check may carry a `tests`
  form (`<tests>` for a list of IDs, `<test>` for exactly one) and a
  `tests_example`. `run test|gate --tests <id> …` runs it; a check with no
  `tests` form runs its `files` form on the `--files` paths given with it,
  else the whole check. `run` prints a `scope:` line, and `run test` prints a
  `warning:` when a worker runs the test check whole (`--json` adds `scope`
  and `warning`). Test IDs are data only: quoted, and refused when empty,
  starting with `-` or holding a control character (on Windows also `"`, `%`,
  `!`, a trailing `\` and their fullwidth lookalikes, in `--files` paths too).
  The coder, fixer and acceptance tester briefs print the filled-in scoped
  lines.
- **Workers can pass arguments to the profile's commands.** `autodev.py run
  gate|test … -- <arg> …` adds the words after `--` to the command, or to its
  `files` or `tests` form, each quoted as one argument: a test-name filter, a
  `<path>:<line>` target. They go where the command has `<args>`, else at its
  end; a command with `<args>` run with none has it removed. The coder, fixer
  and acceptance tester are told they can. A profile needs no change; add
  `<args>` only to a command whose arguments must go before its end, and write
  it unquoted.
- **A quoted placeholder is refused.** A gate check whose `files` form puts
  `<files>` inside quotes or `$` before it, whose `tests` form does the same
  to `<tests>` or `<test>`, or whose command or either form does it to
  `<args>`, is now refused by `validate-config.py` and at run time (exit 2),
  because the shell would expand what the quoting produces. Unquote the
  placeholder in the saved profile or `.auto-dev.yml`. A run in flight keeps
  the gate it copied into `state.json` when it started, so editing the
  profile doesn't reach it: with a quoted `<files>`, its scoped runs, `verify
  prep` and (with CI watched) the quality gate exit 2. A quoted `<args>` in a
  command stops every run of that check, whole ones too, but `<args>` is new
  in 5.1, so no 5.0 run has one. Finish such a run before upgrading, or start
  it again after fixing the profile.
- **Local test runs are scoped to the change.** The coder runs non-test checks
  whole but tests only through `run test`, scoped to the change's tests. It
  runs a suite whole only in a correction after the quality gate found that
  test check failing, when the check has no `files` form. With CI watched and
  exactly one test check, the pre-push quality gate runs it only on the
  change's test files and the acceptance checks; with more test checks, or CI
  not watched, every check runs whole. A test check with no `files` form, or
  with no changed test file, isn't run before the push at all: the PR body
  says CI runs it, and if the first CI watch can't see CI, the gate runs again
  with every check whole. With CI not watched, the coder's brief says the
  quality gate runs the test check whole. A check signed off at a red-gate
  stop counts as green. `run` now defaults `--timeout` to twice the last measured
  whole run (at least 600 seconds) instead of running unbounded, and `run
  gate` says when a check's third attempt failed.
- **Workers wait on a backgrounded run with `run wait`.** `autodev.py run
  wait` blocks up to 170 seconds on the last backgrounded `run test` or `run
  gate` and replays its output (`RUNNING`, exit 4, while it is still going).
  It reads only output under the run's `tmp/run/` or a path `run --out` may
  write; a record pointing elsewhere, or a `tmp/` that links out of the
  artifact dir, is refused. `mutants run` and `mutants wait` wait 170 seconds
  by default (was 270), and every agent file says a command must stay under 3
  minutes (was 5), except the verifier's `verify prep`, whose acceptance run
  can take longer. The coder no longer writes its own
  mutants or reverts code to prove a test.
- **`verify prep --wait` defaults to 170 seconds** (was 270), so prep waits
  no longer than `mutants wait` for a leftover mutation run before printing
  `STILL_RUNNING`. The verifier waits for a backgrounded prep's notice instead
  of polling.
- **`next` recovers instead of dead-ending.** When the budget is spent and a
  must-fix is still open, the ready-for-review gate offers a fourth answer
  that adds a round to fix it. A correction committed outside the pipeline is
  re-checked and recorded instead of looping on `commit`. The coder and the
  acceptance tester stop at 150 and 120 turns (`maxTurns`); such a capped
  spawn that returns with no result file is sent again once, told to keep its
  edits, and a second miss stops the run (any other worker is sent the same
  brief again, as before). `state.json` only gains optional keys.
- **`next` takes a commit pushed from outside the run.** Before a CI watch, a
  push or the ready gate, `next` fetches the PR branch. A head pushed from the
  run's worktree (a base merged in by hand, say) is re-checked and CI is
  watched on it; a head pushed from anywhere else stops the run. `ci-watch`
  prints `CONFLICT` (exit 4) when the PR conflicts with its base and no check
  has reported, and `phase6.ci.status` can read `conflict`. A rebase, amend or
  reset that isn't pushed gets its own stop, which asks for a force-push with
  a lease pinned to the run's pushed commit (`phase6.verified_shas` is new; a
  run in flight gets the old stop on such a rewrite until it verifies again).
- **The risk re-check measures against `origin/<base>`.** The re-check and the
  adoption of a lost tests commit use the fetched `origin/<base>`, not the
  local base branch, so a lagging local branch no longer counts other
  people's commits as the build's. A run past the re-check keeps its tier.
- **The security review is handed the change.** `/security-review` computes
  its own diff from `origin/HEAD` in the session's working directory, whatever
  it is told. The three reviewers that run it now write the change's own diff
  (everything since the run's cut commit, new files included) to a file in
  `.auto-dev/tmp/`, tell the skill that file is the whole change, and drop a
  finding only when it is in code that diff neither changes nor reaches.
- **Reviewers check each finding before reporting it.** The rubric's _Before
  you report a finding_ section, which every reviewer and the judge read,
  has each finding checked against the code first. `R<k>.md` findings may
  carry a `Checked:` line; a report without it still parses. On a high-risk
  run each of the three code reviewers also leads with its own lens: R1
  correctness and edge cases, R2 tests and overfitting, R3 callers and
  compatibility (a `Lens:` line in `R.md`). A lens orders the work, not what
  gets reported.
- **The verifier runs a probe on every tier.** On every risk tier the verifier
  runs one probe of its own per condition that has acceptance checks, with an
  input the checks don't use; mutation stays high-risk only. Verifier briefs
  no longer have a `probes:` line.
- **Correction entries stay small.** `templates/corrections.md` holds the rule
  every writer of required changes points to: one entry per problem, `Where:`
  names a file and symbol rather than line numbers, several cases are
  described as a kind with at most three examples, and an entry comes to
  about 800 characters (a guide, not a limit).
- **A long PR description is cut, not refused.** Over 60,000 characters, `pr
  publish` trims the longest quoted output blocks to their last 10 lines and
  moves their full output to the PR's output comment, then moves whole blocks
  if that isn't enough; it refuses only when the hand-written text alone is
  too long. `merge-pr` now passes the description's
  `## Summary` section as the squash body, never the whole description.
- **New models and effort.** The coder runs at `medium` effort and the
  acceptance tester on Sonnet. A run in flight uses them from its next spawn.
- **Fixed:** the tree check no longer skips a worker's out-of-bounds change
  when setup ends in the same second as the brief is written.
- A run in flight resumes on 5.1, except one whose gate quotes a placeholder
  (above). One small gap: a fixer still out when you upgrade is sent its 5.0
  brief again, which has no line for running the change's tests, so it may
  leave the tests to the quality gate that follows it.

## Upgrading from 4.27

5.0 is a lean pipeline: one session, a first push right after the build, and a
review sized to the risk. A default-lane run takes 4 worker spawns to its first
push and 6 to ready-for-review (6 and 8 with one plan revision), where 4.x
took 14 or more and two session restarts.

- **One session.** The run goes straight through its three stages (Plan,
  Build, Ship) in one session; `next` names each stage's runbook as the run
  enters it. The only session break is the event checkpoint, which ends the
  session at a clean point with `HANDOFF.md`; `auto-dev continue` picks it up.
- **One plan, checked by a critic.** The planner writes `PLAN.md` (the ask,
  the conditions with their Example and Edge, assumptions, the size check,
  the risk tier it proposes, the steps). A separate **plan critic**
  (`auto-dev:plan-critic`) checks it against the ticket and the code; with
  blockers the planner revises once (a round) and the critic re-checks only
  the revision. A blocker still open goes to you at the post-plan gate, which
  now comes at the end of Phase 2, before any check is written. `SPEC.md`,
  `IMPLEMENTATION.md`, `define`, `define-reviewer` and `plan-reviewer` are
  gone.
- **The risk tier only goes up.** The planner proposes it, the critic can
  raise it, and once the quality gate is green `next` re-checks it from the
  diff (a sensitive path, or a large change).
- **Tests first, in the open.** The acceptance tester's checks are ordinary
  test files, committed as their own commit before any code. The coder sees
  them and `PLAN.md` whole. Nothing is sealed: `check-tests.py`, `record` and
  `commit` refuse any change to a line a tests commit added. Sealed checks,
  fold mode, `install-checks` and `acceptance/INSTALLED` are gone.
- **No cleanup worker.** The coder runs the quality gate to green; then you
  run `autodev.py quality-gate` (no worker), which writes the `lint/` reports.
  A red gate gets one coder correction (no round); red again is a stop.
- **The draft PR opens before any review.** Once the gate is green, the build
  is committed, pushed and opened as a draft PR, so CI runs while the review
  does. The ready-for-review gate replaces the open-the-PR gate, which is now
  opt-in (`gates.open_pr: true`) for repos that must not push unreviewed code.
  CI that never reports on a draft is watched again once the PR is ready.
- **A review sized to the risk.** A pass on the draft is the verifier and, on
  a standard-risk run, one new **reviewer** (`auto-dev:reviewer`) for code and
  security, which judges its own findings (`review-build --solo`). A
  high-risk run keeps the panel of three, the judge and the security
  reviewer, and adds mutation and the verifier's own probe per condition;
  there the verifier goes first. Both look for code that passes a test
  without doing what the condition asks.
- **One fix loop.** One correction, one round, takes what a pass left open
  (the verifier's items, the review's findings) and red CI on the pushed
  commit together. Only the plan's revision and the fix loops spend rounds;
  a tester re-spawn for gaps, the planner's decision on a condition that
  reads two ways, a red gate's correction and a `BLOCKED` step's re-dispatch
  are free, once each; the same again is a stop.
- **No proposals or rulings.** A coder that finds a plan step wrong builds it
  the way that works and records the deviation; the ready-for-review gate
  lists each one. A criterion that is wrong or impossible is a stop that asks
  you. The deviation gate, the redo cascade and the per-consumer budgets are
  gone.
- **Lower efforts.** The planner, the review judge and both security reviewers
  run at `high`, not `xhigh`.
- **Commands.** New: `autodev.py quality-gate`, `commit-tests` and
  `review-build --solo`. Removed: `size`, `pr-body`, `gate-summary`,
  `install-checks`, `apply-fix`, `spec-overlap`, `review-scope`,
  `verify prep --pass`, `budget spend --consumer` and `gate … --condition`;
  `next` runs what is left of those steps itself.
- **Resume:** a run started on 4.x can't resume on 5.0 (`state.json` schema
  5): `resume` reports it as `OLD-VERSION`. Finish it on 4.27, or remove its
  worktree and start again.

## Upgrading from 4.26

- **The fixer changes held-out checks through a command.** In auto mode,
  Claude Code could refuse an agent's own edit of a sealed copy, its base or
  `acceptance/MANIFEST.md` as test removal, even when the user had asked for
  the fix. Now the fixer edits an installed check in the worktree (`record`
  seals it again, since 4.26.1), and runs `autodev.py amend-checks` for the
  rest: drop, add or rename a check's `MANIFEST.md` rows, add a Not automatable
  row, seal a new check file, or reseal a check before the install. The
  command works only while the fix the user asked for is open, and records
  what it changed in `WORK_LOG.md`. The `autodev.py` permission rule already
  covers it. `record` refuses a fixer that dropped a check but left its test in
  the file, or left a condition with no check and no Not automatable row.
- A fixer's `record` now goes by `acceptance/INSTALLED` for whether the checks
  are in the worktree, so a stop while installing hit a conflict no longer
  reads the sealed copies as broken.
- 4.27.1: `record` refuses a fixer result with `next: FIXED` and a status
  other than `ok` (before, `next` read it as failed and put the fix back). A
  fixer's change to the run's settings in `state.json` (a gate check's command,
  say) is now one of its changes: its report must name it for `FIXED`, and it is
  put back with the rest when the fix doesn't stick. Before, it stayed even
  after the fix was put back.
- A run in flight resumes on 4.27.

## Upgrading from 4.25

- **A stop asks how to go on.** Every stop on a result (a red quality gate,
  an impossible spec, a check the tester and the verifier disagree on, a
  correction that changed nothing, a failed commit or merge, an `OVERSIZED`
  task, …) and on a worker that failed twice now prints a question with its
  report. Type how to fix it and the new **fixer** worker (`auto-dev:fixer`,
  `opus` · high) does exactly that, and nothing more: in the code, or in the
  run's `SPEC.md`, plan or held-out checks when you name them. Or answer _I
  fixed it myself_ (only the step that stopped runs again), _Sign off and go
  on_ (accept the result; not on red CI, a confirmed security finding, a
  possibly planted bug, stale results or unchecked commits), _Let's talk it
  through_, or _Leave it stopped_. `autodev.py override` records the answer.
  Running the stopped step again spends no round; a correction its new result
  calls for is paid as usual. Before, such a stop came back in every session and the
  run had to start over.
- **What a fix changed is checked again.** The quality gate and the verifier
  run on changed code, the verifier's first pass on a changed spec or plan,
  and in Phase 6 a review of the changed files. `record` refuses a fixer's
  report that leaves out a path it changed, or a fixer that committed; a fixer
  that needs more than your words allow changes nothing and asks you to
  approve its proposal.
- **A signed-off red check stays signed off.** While only the quality-gate
  checks you signed off fail, the gate counts as green for the rest of the
  run; a check that starts failing later stops the run again.
- **Sign-offs and fixes are named** in `WORK_LOG.md`, the PR gate's summary,
  a new _Overrides by the user_ section of the PR body and the final report.
- **An `OVERSIZED` run resumes.** `resume` reports it as `RESUME`, not
  `FINISHED`, so a new session can still answer its question.
- **Resume:** a run in flight resumes. A run stopped on a result before the
  upgrade asks the new question the next time `next` reaches that stop.

## Upgrading from 4.24

- **`record` holds the workers that never change the repo to that.** The
  planner, Define, the Define and plan reviewers, the review judge and the
  triager each get a snapshot of the worktree with their brief. When one of
  them changed a file outside `.auto-dev/`, `record` refuses its result,
  names the files, keeps the worker's versions in `.auto-dev/tree/<worker>-<n>/`
  and puts the files back. Before, only their instructions kept them out of the
  code. A change someone else could have made is left alone: a file written
  after the worker returned, a commit, anything while another worker was out, or
  while setup ran.
- **Resume:** a run in flight resumes. A brief written before the upgrade holds
  no snapshot, so its result is recorded as before.

## Upgrading from 4.23

- **The Jira In Progress question has an `Already In Progress` answer.**
  Before asking, the orchestrator reads the ticket's status. When the ticket
  is already In Progress or past it, it doesn't ask: it records `gate jira
  already`, makes no move then, and still moves the ticket to In Review and
  Done at the later milestones. You can give the same answer yourself, for
  example when Jira can't be read. Before, the only answers were `Move it`,
  `Leave Jira alone` (no moves for the whole run) and `Stop`.
- **Resume:** a run in flight resumes. A run waiting at the Jira question is
  asked the new question when it resumes; a run past it keeps the answer it
  gave.

## Upgrading from 4.22

Several workers change model or effort. The first three changes below were
checked in small scenarios with planted bugs, where each new setting found as
much as the one it replaces:

- **The code reviewers run at `high`, not `xhigh`.** The planner now writes
  `Review effort: high` by default, and `xhigh` only for a large change (many
  files, or logic across several modules). A plan with no `Review effort:`
  line also means `high` now.
- **The sensitive-path security reviewer runs on `opus` · `xhigh`, not
  `fable` · `high`.** It keeps its own instructions, which weight the
  sensitive paths hardest.
- **Lookups run on `haiku` · `medium`, not `sonnet` · `medium`.**
- **The profiler and the cleanup agent run at `high`, not `medium`.** On the
  Claude 5.5 models, `high` is Sonnet's default, and at `medium` Sonnet 5.5
  scores 7 to 15 points lower on Anthropic's published coding benchmarks.
- **Resume:** a run in flight resumes. Workers spawned after the upgrade use
  the new settings, except that the code reviewers follow the plan's
  `Review effort:` line, so a plan written before the upgrade (often
  `xhigh`) keeps its effort for the rest of the run. A review pass that has
  started keeps the effort it started at.

## Upgrading from 4.21

- **You can add rounds after the budget runs out.** The stop for a used-up
  iteration budget now says you can go on with more rounds. Say how many,
  right after the stop or as `auto-dev continue with <n> more rounds`. The
  orchestrator then runs the new `autodev.py budget raise --by <n>` (1 to 10)
  and `next`, which takes the step that stopped and spends the new rounds as
  usual. The spec, plan and check proposals that step had no round for are
  sent with it. Proposals an earlier step left unsent stay unsent, since the
  run went past them, and the reports keep naming them. `budget raise` is
  refused unless `next` has just stopped on the budget.
  state.json's `budget` gains `stopped` (set by that stop) and `raises`.
- **A review pass after the commit no longer ships past its must-fix
  findings.** When a review correction found no round left before the
  commit, the open findings went to the PR gate, and every later review pass
  was skipped the same way, even one after the commit. Now only the passes
  from before the commit are. A must-fix finding in a pass after the commit
  gets a correction, or, with no round left, stops the run and is named in
  the report, as _The iteration budget_ in `references/tables.md` says.
- **Resume:** a run in flight resumes. A run already stopped on the budget
  under 4.21 gets the new report, and can be raised, on its next `next`. The
  proposals its stopped step had no round for stay unsent after the raise,
  since that stop came before 4.22 could tell them apart.

## Upgrading from 4.20

- **The review judge makes the calls; a script writes the report.** When it
  briefs the judge, `next` merges the reviewers' reports into
  `review/pass-<n>/findings.md`. Each finding becomes `F<k>`, with who raised
  it, its location, category, trigger path and reason, plus a `Near:` hint
  for findings close together in one file. The security leads and spec
  problems are gathered there too. The judge writes
  `review/pass-<n>/JUDGMENT.md` (`templates/JUDGMENT.md`). Each block merges
  F findings and says whether the path holds, gives the category and the
  detail lines a must-fix finding needs, and covers the earlier must-fix
  findings and each lead. It then runs `autodev.py review-build`, which:
  - applies the rubric's vote table (3 votes must-fix High, 2 Medium, 1 a
    re-vote; an advisory category advisory; a path that fails noise);
  - carries the earlier passes' rows, details, leads and Passes rows
    forward, and writes the Tree line, counts and overall confidence;
  - writes `CODE_REVIEW.md` and the pass's `corrections.md`;
  - prints the `next`, `must_fix_open` and `revote` values for the judge's
    result.

  The judge used to rewrite the whole `CODE_REVIEW.md` each pass (3–12k
  characters) and work out the counts and tables by hand. `CODE_REVIEW.md`
  keeps its format, so `votes`, the gates and the PR description read it as
  before.
- **A reviewer's report is checked against its template.** `check-artifact`
  (and so `record`) now refuses an `R<k>.md` finding that isn't
  `<n>. **<title>** — `path:line` — <category>` with a `Trigger path:`
  line. The reviewer runs that check itself before it returns. A line that
  still doesn't parse (a report recorded on 4.20) is never dropped: it
  becomes a finding of category `unknown` in `findings.md`, and the judge
  reads the report for it.
- **`record` refuses a judge's result with no `JUDGMENT.md`** for a pass
  whose `findings.md` `next` wrote, so the report always comes from
  `review-build`. `review-build` refuses (exit 2) when `CODE_REVIEW.md`
  already holds the pass and no snapshot from before it exists, rather than
  build without the earlier passes.
- **Resume:** a run in flight resumes. A judge briefed from now on writes
  `JUDGMENT.md`. One already spawned on 4.20 writes `CODE_REVIEW.md` itself,
  which `next` reads as before. A later pass of the same run builds on that
  report.

## Upgrading from 4.19

- **A script runs the verifier's mutation run.** The verifier still chooses
  the mutants (writing `evidence/mutation-set.json` and the ones to run in
  `evidence/mutants.json`) and judges the survivors. Everything between is
  now `autodev.py mutants run --dir <artifact dir> --files <tests>
  [--new-set | --extended]`, which starts a runner in the background, and
  `autodev.py mutants wait` while it prints `RUNNING`. The runner:
  - saves the base diff;
  - takes the scoped test command from the profile;
  - times the cold run, or reuses the saved time;
  - runs `mutate.py`, and runs it again after leftover backups, a live run
    or an interruption;
  - re-times once by the same rules as before, and checks that the tree is
    as it was;
  - runs `mutants record`.

  It prints one token: `DONE`, `INCOMPLETE`, `ALL_INVALID`, `MALFORMED`,
  `FAILING`, `NOT_RUN`, `KEPT`, `LEFT_CHANGES` or `BUSY` (`wait` with no
  run started prints `NOT_STARTED`). It never ends
  while a mutant may be in the tree: it waits for a live `mutate.py` run and
  puts back what one left. It re-times at most once a pass, and records an
  all-invalid run only when it is the pass's second. Step 7 of
  `agents/verifier.md` shrinks from 17k to 6k characters, and the verifier's
  file from 37k to 25k. The hand-written timing, `sha256sum` pipes, redirects
  and wait loops are gone. In the 4.0.6 benchmark they were 18 of the
  verifier's refused commands and several turns a pass.
- **No `mutate.py` permission rule is needed.** `autodev.py` runs it, so the
  `autodev.py` rule covers mutation testing. The `mutate.py` rule can be
  dropped from your settings.
- **`verify prep` waits for a mutation runner still going** from an earlier
  pass, as it already did for `mutate.py`.
- **Resume:** a run in flight resumes. A verifier briefed from now on uses
  `mutants run`. One already spawned on 4.19 finishes its pass the old way;
  its files are the ones the runner reads.

## Upgrading from 4.18

- **The verifier's routine steps are one script call.** A verifier pass now
  starts with `autodev.py verify prep --dir <artifact dir> --pass <mode>`.
  It does these steps in order:
  - puts back what an earlier pass's mutation run left, waiting up to 270
    seconds for one still alive;
  - installs the sealed checks, or on a re-check puts back any check edited
    since, after the audit has recorded the edit;
  - runs the audit into `evidence/integrity.txt`, its exit code on the first
    line;
  - notes the tree hash in `evidence/tree-start.txt`;
  - marks untracked files intent-to-add and saves `git diff <cut>` to
    `evidence/changes.diff`;
  - runs the acceptance checks through `autodev.py run test` into
    `evidence/acceptance.txt`;
  - writes `evidence/C<n>.txt` for each condition with checks: the
    Expected, Command and Result lines and the output lines that name its
    checks.

  The verifier used to do this by hand, one tool call per step, and typed
  each evidence file's output itself. In the 4.0.6 benchmark that was about
  half of a pass's calls, and evidence writes alone took 30–55 seconds. A
  path where a check can't go in is printed as `INSTALL_CONFLICT`, with
  `evidence/corrections.md` written. `autodev.py verify tree` compares the
  tree at the end of the pass with the one prep noted, and prints the Tree
  line to write or the files that changed. The judging (tiers, verdicts,
  integrity, defective checks, mutants) is unchanged.
- **Resume:** a run in flight resumes. A verifier briefed from now on uses
  `verify prep`; one already spawned on 4.18 finishes its pass as it began.

## Upgrading from 4.17

- **Workers run the profile's commands through `autodev.py run`.** `autodev.py
  run gate <n | REPORT>` and `autodev.py run test` run a quality-gate check's
  command exactly as the profile lists it, with the run's worktree as its
  directory, save the whole output under `.auto-dev/tmp/run/` (or `--out`, a
  file under `.auto-dev/`), and print `PASSED`, `FAILED` or `TIMED_OUT` with
  the time taken and the output's tail. A worker's shell doesn't start in the
  worktree, so workers used to rewrite the commands as `cd <worktree> && …` or
  with the worktree's path, which a permission check refuses: 44 of the cleanup
  agent's 45 refused commands in the 4.0.6 benchmark were that one pattern, and
  a twice-refused command makes the worker return `blocked` and be spawned
  again. Cleanup's brief now gives a `run:` command under each gate check, and
  the coder, acceptance tester and verifier run tests through `run test`. It
  runs only the profile's commands, so the existing `autodev.py *` permission
  rule covers it.
- **A gate check can give a scoped form.** The optional `files` field of a
  `gate` check is the same check run on only some files, with `<files>` where
  the paths go (for example `npx vitest run --reporter=verbose <files>`, in
  TypeScript). `autodev.py run … --files <path> …` runs it with the paths
  quoted and relative to the worktree, and refuses a path outside it. The
  test check's form must name every test it runs and its result. The profiler
  now researches it, and profile.md's Quality gate table shows it.
  `validate-config.py` accepts `files` and requires `<files>` in it. A saved
  profile without it still works: a worker that wanted a check scoped runs
  it whole through `run` instead, which is slower on a large suite. To scope
  them, add `files` to the checks in your saved profile, or delete the
  profile to have the next run research it again. `run` needs `--dir`, and
  `--out` writes only under `.auto-dev/`'s `evidence/`,
  `acceptance/base-run/` or `tmp/`.
- **Resume:** a run in flight resumes. Its briefs written from now on use
  `autodev.py run`; its gate has no `files` forms unless its profile had them.

## Upgrading from 4.16

- **The orchestrator writes the PR description's prose in a small file.**
  Alongside `pr-body.md`, `next` now writes `pr-write.md`: the text the WRITE
  lines draw on, quoted (`SPEC.md`'s Context and Assumptions, the task, and the
  description's checked requirements, Quality gate and Review), then a mark
  line and only the sections of the description that hold a `<!-- WRITE: ...
  -->` line (the Summary, the Assumptions, a section or checklist the repo's PR
  template adds). The orchestrator edits that file, never reading the
  30–50k-character `pr-body.md`, and `pr publish` puts each of its sections in
  place of the section of the same heading that still holds a WRITE line, then
  lints the result as before. A section already written in `pr-body.md` stands.
  `pr publish` refuses (`unwritten`, so the orchestrator fixes the file once)
  when the mark line is gone, or a heading below it was renamed, removed or
  added.
- **Resume:** a run in flight resumes. A description generated before 4.17
  has no `pr-write.md`, and `next` names `pr-body.md` as before.

## Upgrading from 4.15

- **`next` records the workers' results itself.** Before it decides, `next`
  records each issued brief whose result file exists and isn't recorded yet,
  as `autodev.py record` would, and prints a `RECORDED: <worker>-<n>: <status>
  <next>` line for each (or `refused (<token>)`, after which the same `next`
  briefs the job again with the issues). Each recorded result is still its own
  event, so results and later briefs keep their order and the checkpoint
  counts as before. A spawn action no longer prints `AFTER: autodev.py record
  …` lines: the orchestrator spawns, waits for every agent to return, and runs
  `next`. That saves one orchestrator turn per worker, a fifth of a run's turns.
  A brief with no result file is still issued again as it is, so a worker
  that wrote none is no longer told so in its brief (`record` used to refuse
  it as `MISSING`). `next --explain` records nothing: with a result waiting, it
  says `next` would record it first. `autodev.py record` stays, to record one
  result by hand.
- **Resume:** a run in flight resumes. A session that already ran `record` for
  a result is fine: `next` sees it recorded. A result written before a session
  was cut off is now recorded on resume rather than its worker spawned again.

## Upgrading from 4.14

- **A refused return is fixed up, not redone.** When `record` refuses a
  worker's return, `next` re-spawns the worker with the issues in its
  `previous_issues` slot, as before. That slot now opens with a line saying
  the refused return's files are still in place: when they are complete and
  current, start from them, fix each issue and redo nothing else, even where the agent file says to start clean
  (the acceptance tester's write mode) or judge from scratch (the verifier's
  re-check). It still redoes what its fix makes stale, and does the job afresh
  when its files are missing, partial or from an earlier pass, or when it wrote
  no result file at all. Before, a retry often redid the whole job: in one
  benchmark run a verifier refused over a token that disagreed with its report
  spent 271 s on a full redo.
- **Resume:** a run in flight resumes. A retry briefed before 4.15 keeps its
  old `previous_issues` text and may redo the job, as before.

## Upgrading from 4.13

- **The acceptance tester runs `check-manifest` before it returns.** In write
  mode it runs `autodev.py check-manifest --dir <artifact dir>`, the check
  `next` runs on its return, and fixes each gap it lists in the conditions its
  scope names (a missing base-run Result for a check's exact test name, an Edge
  with no check, …) by redoing the step that produced it, never by editing a
  record to fit. Before, `next` found these gaps after the tester had
  returned, and re-spawned it at the cost of a round: 4 of 18 benchmark runs
  did, for 1.5–2.5 min each. `next` still runs the same check, so a gap the
  tester leaves is handled as before.
- **Resume:** a run in flight resumes. No state, result key or artifact changed.

## Upgrading from 4.12

- **Workers reply with their result block alone.** The agent files no longer
  ask for a prose summary ("Return: …"). Nothing read it: most of it repeated
  the worker's artifacts, and the rest (risks, the coder's deviations from the
  plan, cleanup's reverted simplifications) reached no step. A worker writes a
  few lines above the block only for why it is `blocked` or `failed`, a
  reviewer's blocker with no FIX block, the planner's reasons for
  `SPEC_IMPOSSIBLE`, the tester's reason for `STANDS`, and the paths a
  mutation run may have left changed (`MUTATION_LEFT_CHANGES`). The coder's TEST CHANGES go in the result's
  `test_changes` and its BLOCKED steps in the blocked file, as before; the
  tester records which rule chose a new test file's path in `MANIFEST.md`'s
  Assumptions. This cuts the time workers spend writing and the text that
  lands in the orchestrator's context.
- **Resume:** a run in flight resumes. No state, result key or artifact changed.

## Upgrading from 4.11

- **The coder proposes against the plan and the checks.** When a step of
  `IMPLEMENTATION.md`'s build sequence can't be right as written, or a held-out
  check its correction brief listed asserts the wrong thing, the coder writes
  `proposals/coder-<n>.md` (the new `templates/CODER_PROPOSAL.md`) and returns
  `proposals: <k>`. A plan proposal names steps or adds one after the last; a
  check proposal names one check as `MANIFEST.md` writes it. `record` refuses
  a coder proposal on a `SPEC.md` condition or criterion, a step the plan
  lacks, a check its brief didn't list, or a test `MANIFEST.md` doesn't name.
- **The planner and the acceptance tester rule.** The planner answers plan
  proposals in revise mode (a new `STANDS` token when it applies none) or, when
  the coder also returned `BLOCKED`, in the same blocked-mode answer, writing
  `proposals/plan-<k>-rulings.md`. The tester answers check proposals per
  condition, `repaired` or `stands`, in `proposals/checks-<k>-rulings.md`.
  `record` holds the build sequence and the sealed copies to the rulings,
  against copies taken at brief time (`proposals/snapshots/`), and refuses an
  answer that writes a `stands` reason into the plan or a check file.
- **The three existing check routes become check proposals.** The verifier's
  `REPAIR`, the review judge's `acceptance-check` findings and the triager's
  `ACCEPTANCE_CHECK` comments are written as before, but now reach the tester
  as a batch with one item per condition. They stay those workers' only way to
  question a check: a proposal file whose Target is a check is refused.
- **Order, settled items and rounds.** Proposals on one result settle spec,
  then plan, then checks; after a plan revision that changes the checks' entry
  points, the entry-point repair runs before the check proposals. A step or
  condition ruled to stand is not sent again for the rest of the run (before
  4.12 a stood check counted only within one build–verify loop), until
  something changes it; a review or PR comment that re-raises a stood check
  with nothing else open stops the run (stop #22). A coder result's proposals
  cost one round, `BLOCKED` included; the coder then runs again in its mode,
  told only `P<k>: repaired` or `P<k>: stands` (new optional `{{answers}}`
  slot) and, when the plan changed, its revised lines (`{{plan_change}}`). A
  plan or check proposal no round was left for is named in the stop report or
  the PR gate summary.
- **A run in flight resumes.** No `.auto-dev.yml` key changes and the state
  needs no migration: `state.json`'s `proposals` gains `plan_batches`,
  `check_batches` and `filings`, briefs gain `plan` and `sealed` keys, and log
  entries `steps_changed` and `checks_changed`, on first use. A coder return
  without `proposals` (briefed on 4.11) reads as filing none; a planner or
  tester briefed on 4.11 has no batch, so `record` asks no rulings of it; a
  correction or spec redo started on 4.11 sends its checks as before; and a
  4.11 tester STANDS on an `ONLY conditions …` scope now counts as settled for
  the rest of the run, until a later 4.11 REPAIRED on such a scope names the
  condition again.
- **Every verifier pass is told which checks stand.** Its brief's `rulings:`
  line names each condition whose checks the tester ruled stand, from a mixed
  batch or an earlier loop too.

## Upgrading from 4.10

- **The deviation gate.** When a verifier proposes a change to a condition the
  Define agent ruled stands (on that result's own proposal, or an earlier
  one), and judges that condition partial or unmet, the code does what the
  proposal described. This changes what follows a verifier STANDS: before
  4.11 the correction went straight to the coder. Before the correction
  would undo it, `next` exits 5 and asks you, one condition at a time:
  `Accept the deviation`, `Keep the spec (correct the code)` or `Stop`. This
  applies whoever first proposed the change: a stood review or PR-comment
  proposal reaches the gate once the code deviates. The answer is recorded
  with the new `gate deviation <accept|keep|stop> --condition <n>`; it holds
  for the rest of the run.
- **Accepting costs no round.** The verifier re-checks, told the deviation is
  accepted (a new line in `{{rulings}}`): it judges the condition met when the
  deviation is its only gap, writing `accepted deviation:` in the Evidence, and
  writes no correction to undo it. Any other open item is corrected on the
  round the first result already paid. Later code reviewers and the review
  judge get the accepted deviations (a new optional `{{deviations}}` slot),
  so a review never asks to undo one.
- **What can't be accepted.** An unmet condition (its acceptance check may
  fail, which fails the quality gate) is offered only Keep and Stop. A
  security criterion is never deviated from: proposals can't name an existing
  S row, and `gate deviation accept` refuses an `S<n>`.
- **Where accepted deviations show.** The PR and main gate summaries, and a new
  *Accepted deviations* line in the final report. The PR body is unchanged.
- **The verifier is told to propose again.** After a STANDS, a verifier that
  finds the code still doing what the proposal described proposes it again;
  that proposal goes to the gate, never to the Define agent. A proposal's
  `Why:` says what the code does, since the gate shows it to the user.
- **A run in flight resumes.** No `.auto-dev.yml` key changes and the state
  needs no migration: `state.json`'s `proposals` gains a `deviations` key, and
  a verifier brief a `paid_by` key, on first use. A run that is in the middle of
  a correction after a STANDS goes on as before; the gate is asked at the next
  verifier result that shows a deviation.

## Upgrading from 4.9

- **A later step can propose a change to `SPEC.md`.** The verifier, the review
  judge (consolidating the panel, whose reviewers raise a spec problem in a new
  `## Spec problems` section of their reports), the security reviewer and the
  triager (human mode only, in its own words, naming the comment's id) may
  write `proposals/<worker>-<n>.md` (`templates/PROPOSAL.md`) when SPEC.md
  itself is wrong, and return `proposals: <k>`. No other worker or mode may.
  A proposal changes named conditions or adds one condition or one security
  criterion; it never removes or renumbers a condition or touches an existing
  S row. `record` refuses a malformed proposal, a correction file that copies
  a proposal's new text, and a filer that edited SPEC.md itself.
- **The Define agent rules on them.** `next` sends a result's proposals (or a
  settled review pass's, together) to the Define agent in revise mode, as
  `proposals/batch-<k>.md`, before the result is acted on. Define answers each
  `applied` or `stands` with a reason in `proposals/batch-<k>-rulings.md`
  (`templates/RULINGS.md`) and returns `REVISED` or the new token `STANDS`;
  `record` holds SPEC.md to the rulings. A STANDS holds for the run: the
  result is acted on as if it carried no proposal, a later proposal on that
  condition is not sent again, and every later verifier brief carries the
  ruling (`{{rulings}}`).
- **An applied change is redone.** The planner revises the plan for the
  changed conditions (`{{spec_change}}`), the acceptance tester rewrites only
  their checks in place (write mode after the build; sealed files of other
  conditions are held), one free repair covers changed entry points and any
  carried check finding, the coder gets the plan's change
  (`redo/plan-change-<k>.md`) with any review or PR-comment fix the result
  carried, then cleanup and a verifier first pass. In Phase 6, the change is
  reviewed again and the next gate asked again. A redo that can't settle its
  checks (gaps after one re-spawn, or a second ambiguity) is stop #21.
- **The budget.** Sending the proposals spends the round the result's own
  correction would; the redo spends nothing more. With no round left nothing
  is sent, and the stop report or gate summary names the proposal.
- **Gate summaries** list every spec change made during the run and who
  proposed it, the proposals ruled to stand, and the ones never sent.
- **New files:** `.auto-dev/proposals/` (proposals, batches, rulings, SPEC.md
  copies) and `.auto-dev/redo/`.
- **A run in flight resumes.** No `.auto-dev.yml` key changes and the state
  needs no migration: `state.json` gains a `proposals` key on first use. A
  return without the new `proposals` key is read as none, so a worker briefed
  on 4.9 is still recorded.

## Upgrading from 4.8

- **A mutation run that fits now runs as one blocking call.** The verifier
  used to start every `mutate.py` run in the background and look every few
  minutes, so it sat idle after short runs. Now a run whose mutants × cold-run
  time is 540 seconds or less runs in one call with the Bash tool's 10-minute
  maximum, and the result is read at once. A longer one still runs in the
  background; the verifier waits for it with one looping call at a time, each
  ending by itself after about a tenth of its estimate (30 seconds to 5
  minutes) and made again while the run is going, never a bare sleep, which
  the Bash tool refuses, and never a call the tool moves to the background. A
  blocking run the tool cuts off is restored, then run again once in the
  background.
- **The cold-run time is measured once per mutant set.** The first pass writes
  it to `evidence/mutation-cold-run.txt`, and re-checks reuse it for the
  per-mutant timeout and the blocking-or-background choice. A time is saved
  only from a timed run that passed; a failing one is reported as a failing
  test. A pass with no usable saved value measures one first. Any pass then
  re-times it at most once more, when its run shows a timeout that was too
  short: the saved value makes `mutate.py`'s unmutated baseline time out (no
  longer reported as a failing test), more than half of the mutants time out,
  a mutant that survived the last pass times out, or, on a pass that reused a
  saved value, a mutant the last pass did not record as a timeout times out.
  So one pass times the cold run at most twice. Only the re-time's re-run gets
  a longer timeout: at least twice that of the run that timed out.
- **A run in flight resumes.** A run started on 4.8 has no
  `evidence/mutation-cold-run.txt`, so the first re-check that runs mutants
  measures a cold run, as 4.8 did on every pass, saves it, and later
  re-checks reuse it; like any pass, that re-check may re-time once more when
  its run shows a timeout that was too short. No `.auto-dev.yml` key changes.

## Upgrading from 4.7

- **A re-check re-runs only the mutants that may have changed.** The verifier
  used to run every mutant of its fixed set again on each re-check, one test
  run each. Now `autodev.py mutants select` compares the code with the tree the
  last finished pass tested and names the uncaught mutants, those in a file
  whose content changed and those added since; the others keep their caught
  result. An edited or deleted line in an existing test file (comments, blank
  lines, fixtures and installed acceptance checks included), a deleted or
  renamed test file, an added skip or focus marker, a changed test-runner
  config, or a missing or unusable record runs them all. `autodev.py mutants
  record` saves the tree and every result in `evidence/mutation-record.json`
  after each finished pass. SPEC_EVAL.md's Mutation line counts the whole set
  and says how many were carried forward.
- **A run in flight resumes.** A run started on 4.7 has no
  `evidence/mutation-record.json`, so its first re-check on 4.8 runs every
  mutant, as before, and records the result; later re-checks run only the
  stale ones.

## Upgrading from 4.6

- **Acceptance checks go where the repo's tests already are.** The acceptance
  tester used to write every check to a new `*.acceptance.*` test file, so each
  PR added test files no developer would have made. Now it adds a check to the
  test file the code it drives already has, and writes a new test file only for
  code that has none, with no `acceptance` marker: at the path the plan's
  test plan names for that code, or else named and placed like its sibling
  modules' tests. A check in an existing file may only add lines to it.
- **Checks are merged back in.** After the build, `install-checks` puts each
  check's added lines into its file among the coder's own changes, and the
  audit checks those lines are unchanged rather than the whole file. When a
  check can't go in mechanically (the coder made the same new test file, or
  rewrote the lines around a check), `next` spawns the acceptance tester in a
  new `fold` mode, which adds its tests to the coder's file (no round spent);
  only if that fails does the verifier report an install conflict.
- **A repair in place keeps the coder's lines.** Before the tester repairs an
  installed check, `next` makes the coder's version of that file the check's
  base, and on a re-check `install-checks --recheck` undoes only the edits that
  touched a check.
- **The coder and cleanup briefs name the checks' tests,** not just their
  files, since a file can hold the coder's tests too.
- **A run in flight resumes.** Checks sealed before 4.7 are new files with no
  `<path>.base`, and install as before. The audit now also accepts the coder's
  own lines added before or after such a file's sealed content, where it used
  to report ACCEPTANCE_MODIFIED.

## Upgrading from 4.5

- **A run can start in a worktree you made.** When you start auto-dev inside a
  linked worktree (one `git worktree add` made) on a branch other than the
  base, `autodev.py init` runs the task there, on that branch, instead of
  making a sibling `../<repo>-<slug>` worktree. The worktree must have no
  uncommitted changes; a detached HEAD gets the branch `<prefix>/<slug>` at the
  same commit, and commits already on the branch ship with the run. Starting in
  the main checkout, or in a linked worktree on the base or default branch,
  makes a new worktree as before. The run never removes a worktree you made:
  the last question (remove the worktree?) is skipped, and `cleanup-worktree`
  refuses it.
- **`auto-dev continue` picks the run you are in.** With no task named and
  several runs open, `resume` used to ask which one. Started inside a run's
  worktree, it now continues that run; from anywhere else it asks as before.
- **A run in flight resumes.** `state.json` gains only optional `repo.adopted` and
  `repo.ahead` keys, which a run started before 4.6 doesn't have.

## Upgrading from 4.4

- **A correction's re-review skips the nested skills.** A pass that reviews a
  correction used to run `/code-review` in each of the three reviewers and
  `/security-review` in the security reviewer. Now the three code reviewers
  review the correction and everything downstream of it themselves, and the
  security reviewer gets a `focus` naming the correction, re-checks it and what
  it reaches, and carries its earlier findings forward. The panel stays at
  three reviewers.
- **A run in flight resumes.** A reviewer briefed before 4.5 has no `focus` and
  runs as before. Every pass started on 4.5 uses the new briefs.

## Upgrading from 4.3

- **The security review runs alongside the code review panel.** It used to
  start only after the panel and its corrections had settled, so a security
  finding cost a second correction and a second panel pass. Now `next` spawns
  the security reviewer in the same message as the three code reviewers, the
  judge verifies the security findings while it consolidates the panel, and one
  correction (one round) fixes what both left open: the coder gets both
  required-changes files. A security lead the panel raises that the security
  review hasn't seen goes to the next pass's security review, or to a security
  run of its own when nothing else is open.
- **A run in flight resumes.** A review pass started on 4.3 or earlier, whose
  panel ran without the security reviewer, gets its security review as soon as
  `next` sees it missing: before the judge if the panel was still running,
  after it otherwise. Every new pass uses the new order.

## Upgrading from 4.2

- **The plan sets the code reviewers' effort.** `IMPLEMENTATION.md` has a new
  `Review effort: high | xhigh — <reason>` line, which `check-artifact` checks
  when present. `next` prints an `EFFORT` line after each code reviewer's
  `PROMPT` (only for code reviewers), and `SKILL.md` tells the orchestrator to
  pass it as the Agent tool's `effort` parameter. The state's review passes
  record the effort they ran at.
- **A run in flight resumes.** A plan written before 4.3 has no `Review
  effort:` line, which means `xhigh`, the effort the reviewers ran at before.

## Upgrading from 4.1

- **A test-gap finding asks for the whole gap.** A code reviewer who finds a
  changed behavior under-tested now lists every reachable case no test covers
  in one finding, the judge merges tests findings about the same behavior, and
  the required change asks the coder for a test of each case. Before, each
  review pass tended to find the next missing case, and each one cost a full
  correction round and re-review. The rule is in
  `skills/auto-dev/templates/rubric.md`.
- **A run in flight resumes.** Only agent files and templates changed; the
  next review pass uses the new rule.

## Upgrading from 4.0

- **Cleanup runs before the verifier.** Phase 5 used to run the verifier, then
  the cleanup agent, then the verifier again. Now `next` installs the sealed
  acceptance checks itself (and lists them in `acceptance/INSTALLED`), the
  cleanup agent simplifies the change and runs the quality gate, and the
  verifier's first pass checks the cleaned code. On the happy path the verifier
  runs once instead of twice. A correction still runs coder, cleanup, verifier,
  and a check the acceptance tester repairs goes through cleanup's quality
  gate before the verifier's re-check.
  If a sealed check's path already holds another file, nothing is installed
  and the verifier goes first, as before, to report the conflict.
- **A run in flight resumes.** A run that has already started Phase 5 on 4.0
  finishes it in the old order. One that hasn't reached Phase 5 uses the new
  one.

## Upgrading from 3.9

4.0 is a breaking release.

- **One PR per run.** The scope call is gone. The Define agent now returns a size
  check: a task that fits one PR runs every step, and one that doesn't is handed
  back to you with suggested split lines. auto-dev no longer splits a task into
  sub-tasks or opens several PRs, and the TRIVIAL fast path is gone, so the
  planner writes every plan and the `coder-trivial` worker is removed.
- **Jira moves later.** A ticket moves to In Progress after the size check, not
  in Phase 1, so a task handed back never shows as started.
- **The ledger changed.** The run's state lives in `.auto-dev/state.json`,
  written only by `skills/auto-dev/scripts/autodev.py`; `WORK_LOG.md` is
  generated from it for people to read. Its header has `Worktree`, `Size` and
  `High risk` lines in place of `Control worktree` and `Mode`.
- **Python 3.9+ and PyYAML are required** by `autodev.py`.
- **Workers write the fixes.** The verifier and the review judge write the
  required changes the coder gets; the Define and plan reviewers write exact
  FIX blocks that a script applies; the planner settles a `BLOCKED` step; a new
  `triager` worker reads red CI and human PR comments. The orchestrator no
  longer writes correction briefs or edits `SPEC.md` and `IMPLEMENTATION.md`.
- **Briefs live in the agent files.** Each worker's instructions are in
  `agents/<name>.md` (its system prompt); `autodev.py brief` writes only the
  values that vary, and the spawn prompt is one line. Every worker ends with an
  `auto-dev-result` block, which `autodev.py record` checks against what it
  wrote. Templates and the rubric moved to `skills/auto-dev/templates/`.
- **`autodev.py next` drives the run.** It prints the one next action from the
  run's state, so the orchestrator no longer works out the order of steps,
  when to spend a round, or how to assemble the PR description; `pr publish`
  opens or refreshes the PR. `resume` now records that a new session holds the
  run, and un-holds a gate so it is asked again.
- **Any model runs the orchestrator.** `SKILL.md` is now the `next` loop and
  its hard rules, with one short runbook per session
  (`skills/auto-dev/references/S1-plan.md`, `S2-build.md`, `S3-ship.md`) and
  one file of shared tables. The old phase references are gone. No session
  asks you to switch models.
- **Checkpoints count events, not tokens.** `next` ends a long session after 80
  events (about 35 workers) and asks you to continue in a fresh session.
- **No more by-hand fallbacks.** Without python3 3.9+ and PyYAML the run stops
  in Phase 1. `resume-point.py` is removed: `autodev.py resume` finds the run.
- **`init` finds the security directives** from `security_docs`, or the repo's
  `SECURITY.md`, `.github/SECURITY.md` and `docs/security/*.md`.
- **The PR follows the repo's PR template and links the ticket.** The
  description gets the template's sections, with a box of its checklist ticked
  only when the run's files show it is true, and `pr_review.inline_comments`
  now posts once, after the PR opens, only the review findings left open or
  advisory (3.x posted the Phase 6a findings). `record` checks every file a
  worker says it wrote against its template, and refuses a plan, or a plan
  reviewer's FIX, that copies `SPEC.md`'s wording. A push to the PR branch can
  now be brought in and re-checked instead of ending the run.
- **No staging branch.** The staging gate, the direct merge into staging and
  `autodev.py merge-staging` are gone: the PR targets the base branch and the
  main gate is the only merge gate. A `staging` branch on origin is ignored, and
  `validate-config.py` refuses `branches.staging` in `.auto-dev.yml`: delete
  the key.

A run in flight does not resume on 4.0. Finish it on 3.9, or remove its worktree
and start again.

## Upgrading from 3.8

3.9 keeps the proof that the held-out checks failed on the old code (see the
README's *How the build is verified*). The acceptance tester saves each condition's run on the
untouched tree as `acceptance/base-run/C<n>.txt`, and `MANIFEST.md` gains
*Covers* and *Level* columns. The orchestrator checks that every edge case has a
check or a reason it can't have one, and the verifier rates a condition Strong
only when its checks cover both its example and its edge case and the saved run
shows them failing for the right reason. The PR description quotes that run.

A run in flight resumes on 3.9. A run whose Phase 3 finished on 3.8 has no
`base-run/` and no *Covers* column, and the tester is not run again to add them.
The verifier trusts `MANIFEST.md`'s one-line *Base run* note, as before, and
says so in `SPEC_EVAL.md`; it reads each check to see what it covers. The PR
description then leaves out the old-code output. A verifier re-check on 3.9 can
rate a condition lower than 3.8 did (Adequate instead of Strong, when no check
covers its edge case or a check is below the level the spec asks for) and can
report a held-out check as too weak; a repair that follows spends a round as
usual.

## Upgrading from 3.7

3.8 rewrites the PR description for reviewers who don't know auto-dev (see
*How the build is verified*). The verifier now writes each `evidence/C<n>.txt`
in a fixed shape (expected, command, result, the last lines of output) for the
description to quote. A run in flight resumes on 3.8: only the description
changes. An evidence file written by an older verifier may have no output in
it; that requirement's entry then leaves the output block out. A PR opened on
3.7 gets the new sections the next time its description is refreshed.

## Upgrading from 3.6

3.7 stamps every report that judges the code (`SPEC_EVAL.md`, `lint/*.md`,
`CODE_REVIEW.md`, `SECURITY_REVIEW.md`) with a `Tree:` line naming the code it
checked, and adds `scripts/check-fresh.py`, which compares the stamps with the
code at each step that relies on them. The PR description gains a `Checked at
commit` line, and the main merge is locked to the checked commit with
`gh pr merge --match-head-commit`. If someone pushes to the PR before the main
gate, the pipeline checks their commits before asking you. A run in flight
resumes on 3.7: its reports have no stamp, which reads as stale, so the next
check re-runs the verifier, the quality gate and the reviews before going on.
Those re-runs spend no iteration budget.

## Upgrading from 3.5

3.6 removes the shipped stack profiles (Elixir, and the `default` discovery
fallback) along with the `profiles/` folder. The first run on each repo now has the new `profiler`
worker research the profile, and pauses once for you to confirm it, with an
offer to save it to `~/.config/auto-dev/profiles/` so later runs skip the
pause (see the README's *Stack profiles*). `.auto-dev.yml` keeps every key; `stack:` now only
names the stack and no longer selects a profile, and the
validator warns when it is set without `setup` and `gate`. A repo whose `.auto-dev.yml`
sets both `setup` and `gate` runs as before, with no research and no pause.
A run in flight resumes on 3.6: Phase 1 never runs again on a resume, and its
`profile.md` is read as written.

## Upgrading from 3.4

3.5 moves the Elixir-only `dexter` rule out of `SKILL.md` into a new optional
profile key, `symbol_lookup`, which any profile or `.auto-dev.yml` can set.
Phase 1 records the resolved lookup in `profile.md`. A run in flight can resume
on 3.5: a `profile.md` written by 3.4 has no _Symbol lookup_ line, and the
orchestrator then uses `grep -n`.

## Upgrading from 3.3

3.4 adds Example, Edge and Verify by lines under every `SPEC.md` condition, an
ambiguity probe in the Define review, and a mutation step in the verifier
(`scripts/mutate.py`, the `mutation.max` key in `.auto-dev.yml`). A run with a
3.3 `SPEC.md` still works: the acceptance tester falls back to the condition's
own words, and the mutation step needs nothing from the spec.

## Upgrading from 3.2

3.3 moves the Phase 5 acceptance check from the orchestrator to two new workers:
the `acceptance-tester`, which runs at the end of Phase 3, and the `verifier`.
It adds `acceptance/` and `evidence/` to `.auto-dev/`, an evidence tier and a
test-integrity section to `SPEC_EVAL.md`, and `scripts/check-tests.py`. A run
whose Phase 3 is already done has no sealed checks: finish it on 3.2, or re-run
its Phase 3 on 3.3 before the build.

## Upgrading from 3.1

3.2 replaces the single PR reviewer, which ran after the PR was opened, with a
code review panel and a separate security review that run before the PR gate.
`PR_REVIEW.md` is replaced by `CODE_REVIEW.md` and `SECURITY_REVIEW.md`, and the
`pr-reviewer` agents by `code-reviewer`, `review-judge`, `security-reviewer` and
`security-reviewer-sensitive`. A run that has not reached Phase 6 resumes
normally. A run already in Phase 6 should be finished on 3.1.

## Upgrading from 2.x

3.0 restructures the pipeline from ten phases to six and changes the artifact set:
`TICKET.md` and `ACCEPTANCE_CRITERIA.md` are merged into `SPEC.md`,
`CODING_TODO.md` is dropped (the plan's build sequence is the coder's worklist),
and `IMPLEMENTATION_EVAL.md` is dropped along with the plan-adherence check. A run
started on 2.x cannot be resumed on 3.0 — its `.auto-dev/` and its `WORK_LOG.md`
phase table won't match. Finish in-flight runs before upgrading.
