# Shared tables

The facts all three runbooks rely on, stated once. `autodev.py next` applies
every rule here by itself; this file is for explaining a stop or a question to
the user, and for the few steps `next` hands to you.

## Contents

- [The iteration budget](#the-iteration-budget)
- [Stop conditions](#stop-conditions)
- [Hold and Stop](#hold-and-stop)
- [Overriding a stop](#overriding-a-stop)
- [What each gate option does](#what-each-gate-option-does)
- [Freshness: when a report no longer matches the code](#freshness-when-a-report-no-longer-matches-the-code)
- [Lookups](#lookups)
- [Codes](#codes)

## The iteration budget

One budget of revise rounds per task: `iteration_budget` in `.auto-dev.yml`,
default 4. `next` spends a round before the action that needs it and prints a
`BUDGET:` line when it does. You never spend one yourself.

Each of these spends one round: each correction after a review pass (one
round for everything the pass left open: the review's findings (the coder's
evidence among them, and a check or condition it calls wrong, which the
coder changes too), the planner's revision that
reconsiders the approach once three review passes in a row have each found
must-fix issues (it costs no round of its own), and red CI on the pushed
commit, which joins it), for people's comments on the PR (those of people
with write access, which the coder acts on; given back when the coder only
answers them, changing nothing), or for red CI alone (given back when the
coder finds nothing in the change to fix: stop #15).
No plan revision spends a round.

When none is left, `next` stops (#11): its `REPORT` names what is still open,
one item at a time, and its `QUESTION` offers _Add 1 round_, _Add 2 rounds_
and _Add 3 rounds_ (each `AFTER` line a `budget raise --by <n>`), and _Leave it
stopped_. A typed number of rounds (1 to 10) runs the typed-rounds `AFTER`
line with that number; any other typed answer is an instruction for the
fixer, as at any stop. One exception: a review pass's correction with no
round left before the PR is marked ready goes on to the ready-for-review gate,
whose summary names every open must-fix finding and the `budget raise`
command: when the user asks for more rounds there (in their own words; the
gate keeps its four answers, AskUserQuestion's limit), run it with their
number, and `next` spends one on the correction for what is open (the gate
comes again after it). `budget raise` adds rounds (1 to 10)
whenever the user asks for them: at a budget stop `next` then takes the step
that stopped, spending the new rounds as usual; any other time they wait for
the next correction. Never run it unasked.

Free (no round), but bounded: the acceptance tester's one more go for gaps
(gaps again stop) and its rewrite for the other reading of an ambiguous
condition, the coder's corrections for a red quality gate (up to two, the
second only when the first changed what fails; red after them stops), and
the planner's decisions on a condition that reads two ways or on a `BLOCKED`
step (up to three in a row each; after the third, a `BLOCKED` step again
stops, and the user's retry or fix there gives the planner three more, while
a condition that still reads two ways is built as the tester read it and asked
at the ready-for-review gate). Free: every review pass, every
coder verification on its own (after another worker or an outside commit
changed the code, or the risk re-check raised the tier), every
quality-gate run, a user's "Revise plan" at the post-plan gate (as often as
they ask), a re-spawn after a worker failed once, the entry-point repair a plan revision calls for, a stop
and whatever the user's answer to it runs (a fix, a retry, a sign-off), the
re-check after a sign-off, a question on the contract carried to the
ready-for-review gate (a reading, a spec problem), and a fix the user names at
the ready-for-review gate with the review pass on it. Open items a re-check finds are a new
correction, paid as usual.

A follow-up job sent to the worker that did the job before it (`next`'s
`CONTINUE` line; `continue_workers: false` in `.auto-dev.yml` turns this off)
costs what the same job sent to a fresh spawn costs: the same round, or none,
and one spawn. So do the two asks `next` sends the same way before a re-spawn
or a stop: a worker of this session whose agent ended with no result file (the
plugin's hook saw it stop) is asked to write it from the work it did (the same
brief, which doesn't count toward stop #7's three spawns), and a job blocked
twice running goes back once, told to find another way, to the worker that
returned the second `blocked` (a fresh one after a checkpoint); stop #6 comes
at the third. A lookup is never sent back.

## Stop conditions

Each one ends with `next` exiting 4 (or the command named exiting 1). Tell the
user the `REPORT` lines. The worktree and `.auto-dev/` stay. Every stop `next`
reports, except #1–#3 (setup: the `REPORT` says how to go on), #19 and a
merge whose outcome is unknown, comes with a `QUESTION`: the user can override
it (_Overriding a stop_, below).

| # | Condition | Detected by |
|---|---|---|
| 1 | `gh` missing or signed out, `origin` not on GitHub, python3 < 3.9 or no PyYAML | `next` (setup) exit 4 |
| 2 | invalid `.auto-dev.yml`, the profiler leaving no usable draft twice running (not ok, an invalid draft, or one of each), no test command in the quality gate, the user's Stop at the profile question or the gate-check question, a setup worker that never returned | `next` (setup) exit 4 |
| 3 | a seeded file not gitignored, a setup command missing or failing (the run is kept: once the file the `REPORT` names is fixed, `auto-dev continue` runs setup again); in a worktree the user made, uncommitted changes, another task's run or a stray `.auto-dev/` there, or no `origin/<base>` it shares history with; a base origin doesn't have (the `REPORT` says whether it came from `--base`, `branches.base` or the default branch), before anything is made; a `--base` other than the base of the task's run that exists, which is fixed for that run | `next` (setup) exit 4 |
| 4 | the run was started on auto-dev 3.x, 4.x or 5.x | `resume` prints `OLD-VERSION` |
| 5 | the task is too big for one PR | the planner returns `OVERSIZED` |
| 6 | a worker did not return ok twice running: it stopped on purpose, failed, or one of each; `blocked` twice running is first sent back once (not a lookup's), and stops at the third (lifted by `auto-dev continue`) | `next` records a second result that is not ok (a third `blocked`) |
| 7 | a worker was spawned three times and never left a result `next` accepts; or a worker with a turn cap (`maxTurns`: the coder 250 turns, the acceptance tester 120) ended without writing its result file twice: after the first miss (and an ask to write it that brought none) `next` sends it out once more, as a new brief that tells it to keep its edits and finish (lifted by `auto-dev continue`, which gives it that one more go again) | `next` |
| 8 | the planner judged the conditions impossible to meet | planner returns `SPEC_IMPOSSIBLE` |
| 9 | the quality gate is still red after the coder's corrections for it (up to two; the second only when the first changed what fails), on the Build stage's gate or on the gate run whole after CI can't be watched, or a check rewrites the code on every run, or `next` asked for the gate 3 times on the same code and no run was recorded (it never finished: run it in the background), the gate on the untouched code before the plan included. _I fixed it myself_ runs the gate again; a sign-off (not for a gate that never finished) counts the failing checks green for the rest of the run | `autodev.py quality-gate` exit 1, then `next` |
| 10 | the mutation step of the coder's verification may have left a planted change in the source (in the Build stage or any correction) | coder returns `MUTATION_LEFT_CHANGES` |
| 11 | the budget ran out (a review pass's correction before the PR is marked ready goes to the ready-for-review gate instead, whose summary says how to add rounds). Its question offers 1, 2 or 3 more rounds (`budget raise`, above), a fix you type, or leaving it | `next` |
| 12 | a report is stale again right after its own re-run (lifted by `auto-dev continue`) | `check-fresh`, inside `next` |
| 13 | the pass's reviewer did not return ok twice running (lifted by `auto-dev continue`) | `next` |
| 14 | the commit failed, or does not carry the checked code (a change to an acceptance check or a condition is never a cause: it is shown at the gates, not refused); or, in a run whose checks were committed before the contract's seal existed, a base merge that changes a check's lines (`commit` refuses CHECKS-CHANGED: the user settles the lines, then _I fixed it myself_); or a conflict marker is still in a file the base merge conflicted in when its commit is due (the user says how to resolve it, or resolves it by hand without committing or aborting the merge); or a file the running app left in the worktree (`app down`'s `appeared:`, recorded in `.auto-dev/app-appeared.json`) is still there when a commit is due: the report names each one, and the user deletes it or lists it in the repository's local exclude file, never `.gitignore`, which is part of the change (an index entry is unstaged first; the report gives the command), and fixes the recipe; or keeps it in the change only by naming it: the fix option, whose fixer names it in its Changed list. A worker's own run rewriting the file takes nothing in: the stop still asks. Lifted by `auto-dev continue` | `commit` exit 1 or 3, then `next`; for a file the app left, `next` before the commit (`commit` refuses it too, exit 2) |
| 15 | CI is red and a person is needed: the coder read the failing logs and its correction changed nothing (it returned `UNCHANGED`, or changed nothing), because no red check was the change's: a flaky test, the runner, the network or a service, a missing secret or setting, permissions, a missing approval, or a failure the base branch has too. The report names each red check (from the run's own CI watch) with the coder's mark for it (`needs a person`, `caused by the change`, or `not said`) and the coder's summary file (`ci/coder-<n>.md`, one line per red check) for the user to read; the coder's words from the logs never reach the orchestrator. A a correction for red CI alone gives its round back. Reported before Jira moves to In Review. Lifted by `auto-dev continue` once the cause is fixed and CI re-run on GitHub: CI is watched again (the run never re-runs CI). No sign-off | `next`, after the coder's CI correction |
| 16 | someone pushed commits to the PR branch the pipeline didn't check, seen before a CI watch, a push or a gate (and at the main gate), and `next` can't bring them in itself: it fast-forwards a clean worktree that is behind them with no stop, so this stop comes only when the run's own unpushed commit diverged from them or a correction is uncommitted. Lifted once the user brings `origin/<branch>` into the worktree with the command the report names (a `git merge` and a push when the branches diverged; `git merge --ff-only` with an uncommitted correction set aside in a stash first and popped after) and says `auto-dev continue`: the commits are re-checked, an uncommitted correction with them, then the run goes on. A head pushed from the worktree is re-checked with no stop. When no one pushed but the user rebased or amended the branch in the worktree and didn't push it (the PR branch still at the commit the run verified and pushed), the report instead asks the user to push the rewritten branch themselves (`git push --force-with-lease`; the run never force-pushes) and say `auto-dev continue`: the run goes on from the push | `next` (the PR branch fetched; `check-fresh --ref` at the main gate) |
| 17 | CI is red at the main gate | `next` |
| 18 | GitHub refused or only queued the merge | `merge-pr` exit 3 or 4, then `next` |
| 19 | the user chose Stop at a gate or pause | `gate … stop` |
| 20 | the reviewer found PLAN.md's conditions contradicting: it marked a condition blocking (`- condition <id> (blocking, contradicts <other id>): <why>`) in `spec-problems/<worker>-<n>.md` because no change can meet the conditions together as written, so the build can't go on around it. The report names each blocking item; the user decides, and a sign-off keeps it as written. A retry or a fix there sets the reviewer's result aside, so its other questions go with it and come back only if the next reviewer finds them again. A line that starts `- condition` or `- missing` in another form is refused by `record`, never dropped. Any other spec problem (a condition wrong for the ticket but buildable, a missing criterion) is no stop: the run goes on building to PLAN.md as written and the ready-for-review gate asks it (_What each gate option does_). Neither is a check or condition the coder changed or added during the build: the reviewer judges it and the ready-for-review gate lists it first | `next`, on a result with a blocking spec problem |
| 21 | not used since 6.0 (the acceptance tester ruling a questioned check right as written): the coder changes a check the build shows wrong itself, with its reason, and a finding or PR comment that calls a check wrong goes to the coder | — |
| 22 | a free step came round once too often: the acceptance checks still have gaps after the tester's one more go, or the coder stopped a step again after the planner's third decision in a row in the same change. (A condition that still reads two ways after the planner's third decision is no stop since 6.0: the checks test the acceptance tester's reading, and the ready-for-review gate asks the user) | `next` |
| 23 | a CI watch run since the pushed commit was made reported on another commit (`ci-watch` run without `--sha`, so it watched an unpushed tests commit on top) twice: after the first, `next` asks for the watch again on the pushed commit, with no stop; the second means CI never reported on the commit that ships. The report names both commits. Lifted by `auto-dev continue` or _I fixed it myself_: CI is watched on the pushed commit again. No sign-off | `next` |
| 24 | the PR conflicts with its base and git refused to start the merge of the base `next` makes (a file in the worktree in the way, say): nothing changed or pushed, and _I fixed it myself_ merges again; or the merge whose conflicts the coder's correction was resolving is no longer in progress (no MERGE_HEAD: a reset, a stash or an abort) while the worktree still holds changes: the run never commits the base's changes with one parent, so the user merges the base again (resolving it) or puts the worktree back to the commit before the merge, then _I fixed it myself_ (a merge given up with the worktree back needs no stop: the next conflict merges again). No sign-off. A merge that changes the acceptance checks or the conditions is no stop: a conflict in a check file goes to the coder like any other, and each change shows at the gates as a contract change, its reason "merged from the base (<base> at <sha>)" | `next` |

`next` counts each stop it reports by this number in `.auto-dev/metrics.json`
(`none` for a stop the table doesn't number), once while it keeps reporting
the same stop: an answer to the stop other than talk or leave, a setup run
again, or any other step makes the next stop count again. A hold is not a
stop, and neither is a step `next` could not take.

## Hold and Stop

They are different states.

- **Hold** pauses the run at one gate: the open-the-PR gate (when on), the
  ready-for-review gate or the main gate. The phase is `held`. Starting a new session and saying
  `auto-dev continue` asks **that gate** again, starting with its checks, since
  the code may have changed meanwhile.
- **Stop** ends the run. The phase is `stopped`. Nothing resumes it: `resume`
  reports it as `FINISHED`. This is a gate's `Stop` answer. (An `OVERSIZED`
  task (#5) marks Phase 2 stopped too, but `resume` picks it up, since the user
  can still override it.)

Every other stop (exit 4) leaves the phase open, and `next` decides again in
the next session:

- **Evidence from the running application that is not there** (no number):
  the PR description shows what `autodev.py app` recorded for each condition
  the coder's report says was exercised in the running app, and `next`
  checks it before generating the description (and `pr publish` again). When
  a condition has no valid observation on the report's tree, or a file its
  run names is gone or changed, `next` stops and names each one; nothing is
  published. _I fixed it myself_ has the coder verify again (its verify
  mode, no round), which observes the app anew. When the evidence fails
  again after that, the stop offers a sign-off: the description is published
  with those conditions marked "Not verified against the running system", and
  the sign-off listed in it; a later coder result is held to its evidence
  again. When `pr publish` refuses twice running because the evidence changed
  after the description was generated, `next` stops instead of generating a
  third time; `auto-dev continue` goes on once nothing writes there. Never
  edit a file under `.auto-dev/evidence/running/`.
- A stop on a **worker** (#6, #7), a refused `pr publish`, a red CI run the
  code can't fix (#15) and a CI watch on another commit (#23) are lifted when
  the user fixes the cause and says `auto-dev continue`: the worker is spawned
  again, the PR published again, or CI watched again. A session that ended at a checkpoint (`handoff
  --checkpoint`) lifts nothing: it ended at a clean point, with no stop to
  lift, so a worker that failed once before it and once after still stops.
- A stop on a **result** (a red quality gate #9, an impossible spec #8, a
  mutation that may have left changes #10, conditions that contradict #20, …) comes back in a resumed run,
  since the result is still there. The user overrides it, in the same session
  or a new one (below). The budget stop (#11) is lifted when the user adds
  rounds (its _Add 1 / 2 / 3 rounds_ answers, or `budget raise` with the
  number they give), then `next` takes the step that stopped; or by a fix
  they type, after which the quality gate, a commit and a review pass run on
  what the fixer changed, at no round. Rounds asked for at the
  ready-for-review gate are added the same way.

## Overriding a stop

`next` saves the stop it reports in `state.json` and asks the user how to go
on. Each answer's `AFTER` line runs `autodev.py override`, which records it,
then `next` acts on it. Running the stopped step again spends no round; a
correction its new result calls for is paid as usual.

| Answer | Records | Then |
|---|---|---|
| a typed instruction | `override fix --text "<the user's words>"` | the **fixer** is spawned with the words, its consent. It does what they say: in the code, the tests, or the run's PLAN.md or acceptance checks when they name them. A change the fix needs in the repo's tooling or another module that the words don't name, it makes and lists in its report's `## Beyond the instruction` section (one ``- `<path>` — <why>`` line each, or `none`); the ready-for-review gate shows each one to decide (the main gate one made since), and the PR description names it; one no longer in the branch's change (put back) drops out. A change to PLAN.md, an acceptance check, a dependency (a manifest or lockfile entry, an install), CI's configuration or `.auto-dev.yml` that the words don't ask for needs the user's consent: `NEEDS_CONSENT`. A change to CI's configuration, a lock file or `.auto-dev.yml` listed under Changed only (made at the words, which no script can read) is shown the same way, as made at the user's instruction. `FIXED`: the step that stopped runs again, and so does what depends on what changed (the coder's verification and the quality gate on changed code; in Phase 6, a review pass on the changed files). The paths the fixer changed are read from the tree, never from its report's Changed section, except a file the running app left, which it keeps only by naming it under Changed (#14). `record` refuses a report whose `## Beyond the instruction` section is missing, malformed, names a path it didn't change, or names one that needed consent (the run's files, an acceptance check file, `.auto-dev.yml`, a CI configuration path, a package manager's lock file, never a source file that only has `lock` in its name); `next` exits 2, never reads it as none, when that section can't be read as it settles the fix. A check the fixer edits in the worktree is committed as a new tests commit once its fix is recorded, and `check-tests.py` guards it from then on; for a change to MANIFEST.md's rows it runs `autodev.py amend-checks`, which works only while its fix is open. `record` refuses a dropped test still in its file, a condition left with no check and no Not automatable row, and reads `FIXED` with a status other than ok as no fix. A change to the run's settings in `state.json` (a gate check's command) counts as a changed path: kept with `FIXED`, and then shown at the gates and in the PR with each setting's old and new value; put back otherwise. Auto mode can refuse an agent's own edit of those files as test removal. `NEEDS_CONSENT` (the fix needs a change to PLAN.md, an acceptance check, a dependency or CI the words don't ask for) or `CANNOT_FIX`: whatever it changed is put back, and the question comes again, with its proposal or its reason |
| Approve the fixer's proposal | `override approve` | the fixer runs again, told to do what it proposed; a contract change it makes then shows with the proposal as its reason (at the ready-for-review gate, the user's new Fix these first words are the reason instead) |
| Add 1 round / Add 2 rounds / Add 3 rounds (the budget stop, #11, only; a typed number up to 10 too) | `budget raise --by <n>` | the rounds are added; `next` takes the step that stopped, spending one of them |
| I fixed it myself (not at the budget stop: `override retry` is refused there) | `override retry` | the result that stopped is set aside and its step runs again; a worker that failed twice, a refused `pr publish`, red CI or a CI watch on another commit (#6, #7, #12, #15, #17, #23) get what `auto-dev continue` gives them |
| Sign off and go on | `override signoff --text "<why>"` | the result is accepted as if it had passed: a red gate as green (for the rest of the run, while only the checks signed off fail), contradicting conditions (#20) as written (each later worker that judges them is told the user kept them, `spec_kept` in its brief), open findings as known (the ready-for-review gate names them), an `OVERSIZED` task as fitting, evidence from the running application that failed its check again after a retry as absent (the description marks those conditions "Not verified against the running system"). Named in `WORK_LOG.md`, the ready-for-review gate's summary and the PR body. Never offered on red CI, a confirmed security finding, a mutation that may have left changes, a stale report, impossible conditions or commits the pipeline didn't check |
| Let's talk it through | `override talk` (records nothing) | talk it over with the user, sending a `lookup` for any fact about the code; then `next` asks again |
| Leave it stopped | `override leave` | the stop is reported without the question for the rest of the session; `auto-dev continue` asks again |

`override` is refused (exit 1) when `next` did not just stop on a step that
can be overridden, for a sign-off the stop doesn't offer, and for a fix with no
instruction.

## What each gate option does

`next` prints the gate's question and one `AFTER` line per option. Run the line
for the option the user picked, filling in `<the user's words>` or `<why>` with
what they said, then run `next`.

| Gate (when) | Option | Records | Then |
|---|---|---|---|
| Jira (Phase 2, with a ticket, once the size check says FITS) | Move it | `gate jira proceed` | you move the ticket; Jira moves at each later milestone too |
| | Already In Progress (also run without asking when the ticket's status shows it) | `gate jira already` | no move now; Jira moves at each later milestone |
| | Leave Jira alone | `gate jira leave` | no Jira move for the rest of the run |
| | Stop | `gate jira stop` | the run stops |
| Post-plan (end of Phase 2, before any check is written; on when the risk tier is high or `gates.post_plan: true` in `.auto-dev.yml`) | Approve & build | `gate post-plan proceed` | Phase 2 ends; the acceptance tester writes the checks |
| | Revise plan (tell me what to change) | `gate post-plan revise --reason "<the user's words>"` | the planner revises (no round); the gate is asked again |
| | Stop | `gate post-plan stop` | the run stops |
| Open the PR (Phase 6, before the first push; only with `gates.open_pr: true` in `.auto-dev.yml`) | Open PR | `gate pr proceed` | commit, push, open the draft PR |
| | Hold (don't push yet) | `gate pr hold --reason "<why>"` | the run is held before anything is pushed |
| | Stop | `gate pr stop --reason "<why>"` | the run stops; nothing is pushed |
| Ready for review (Phase 6, once the reviews on the draft PR settle and CI on it was watched) | Mark ready for review | `gate ready proceed` | `gh pr ready`, then Jira In Review, CI once more, people's comments, the main gate |
| | Fix these first (say what) | `gate ready fix --reason "<what the user wants fixed>"` (their words as typed, codes and all: `gate` records a key to the codes they name) | the fixer does what they said (no round), listing any tooling or other-module change beyond their words, which this gate then shows; once it fixed something, the quality gate, a commit and a review pass run on it, and this gate is asked again. A fixer that proposes something else or can't do it changes nothing, and the gate asks again, saying so |
| | Hold (keep it a draft) | `gate ready hold --reason "<why>"` | the run is held; the PR stays a draft |
| | Stop | `gate ready stop --reason "<why>"` | the run stops; the draft PR stays open |
| | more rounds, asked in the user's words (when a review pass left must-fix findings open for want of a round, before the PR is marked ready; not an answer of its own) | the `budget raise --by <n>` the gate's `SUMMARY` names | the rounds are added; `next` spends one on the correction for what is open, then the review pass and the commit, and asks this gate again |
| Main (Phase 6, once CI and human comments are settled) | Merge PR into `<base>` | `gate main proceed` | `merge-pr`, then Jira Done (In Review stays when the base isn't the repo's default branch: `references/gates-and-jira.md`) and the final report |
| | Hold | `gate main hold --reason "<why>"` | the run is held at the main gate |
| | Stop | `gate main stop --reason "<why>"` | the run stops; the PR stays open |
| Worktree (after the final report) | Remove it / Keep it | `gate cleanup proceed` / `keep` | the worktree (and `.auto-dev/`) is removed or kept |
| Red on the base (Phase 1, before the plan; one question per gate check red on the untouched code, except one that failed only on the run's own files under `.auto-dev/`, which the coder fixes unasked) | Fix it in this run (not offered for a command that can't run) | `gate base fix --report <REPORT>` | the planner plans it and the coder's build fixes it, listed as a deviation; until then the gate holds it red as usual |
| | Sign it off as already red | `gate base signoff --report <REPORT>` | it doesn't block the quality gate while every line of its output is one the base run's had (positions, timings and counts that fell aside); the PR's quality-gate section names it. New failures are the coder's to fix. CI that runs it stays red: the CI stop names the sign-off |
| | Stop | `gate base stop --report <REPORT>` | the run stops |
| Profile fix (Phase 1, before the plan; the profiler fixed the profile for a gate check whose command could not run on the untouched code) | Use it and save it for this repo (only with a save path) | `gate profile save` | the fix is saved as the repo's profile and the run uses it; setup runs again if it changed, then the checks it changed, on the untouched code |
| | Use it for this run only | `gate profile run-only` | the run uses it (`.auto-dev/profile.yml`); nothing is saved; then as above |
| | Change something (tell me what) | `gate profile change --reason "<the user's words>"` | the profiler redoes its fix as the user said; asked again |
| | Keep the profile as it is | `gate profile keep` | nothing changes; the check is asked about as red on the base |
| | Stop | `gate profile stop` | the run stops |

The ready-for-review gate lists first, before any other decision, each change
to the contract since the checks were sealed (a diff against the copy
state.json keeps, which never changes afterwards): each condition changed,
added or removed, PLAN.md's other condition lines, Context or Assumptions
changed, each sealed file changed, added, removed or moved, each MANIFEST.md
row (Not automatable ones too), a lowered `Risk:` or `Review effort:`, and an
edit to the sealed copy itself, each with the reasons given for it as it is
now (or "no reason given", or "no reason given for the latest change").
Going on accepts them; to reverse one, the user answers Fix these first
naming it, and the fixer puts it back as sealed, which drops it from the list
(what the fixer changed is noted as the user's, and the reviewer treats the
coder changing it again as a must-fix). No script refuses a contract change.
Right after them, before every other decision, it asks each question on the
contract the run carried here instead of stopping (`scripts/lib/questions.py`;
none costs a round): the planner's reading of a condition that reads two ways
(the build follows it; after the planner's three decisions in a row, the
tester's reading), each with both readings, and each spec problem the
reviewer raised that doesn't block the build (a condition it finds wrong, which
the build meets as written, or a criterion missing, which the build goes
without). Going on (Mark ready for review) keeps each: the planner's reading,
or PLAN.md as written; later reviewers are told each one raised, so it is not
raised again, and the coder each one kept. To change one, the user answers
Fix these first naming its code (use the other reading, or say how to change
the condition): the fixer changes the condition, its checks and the code as
they say, then the quality gate, a commit and a review pass run, and the gate
is asked again without it. A question whose condition changed since it was
raised drops out the same way (the change shows as a contract change). The PR
description lists each question with what the user answered, and the main
gate asks only one raised since (a review pass after PR comments), listing
the rest as seen. The main gate asks about a change made since as its first
decision. After the coder's deviations, the gate lists each change a fixer
made beyond the user's words (the repo's tooling, another module), with its
reason, each dependency manifest it changed (listed beyond their words or
not: a manifest also holds scripts, so it is shown, never refused), and each
change to CI's configuration, a lock file or `.auto-dev.yml` it made at
their words, for the user to accept or have put
back with Fix these first (one no longer in the branch's change drops out);
the main gate asks about one made since, and lists the rest as seen. It lists
each pre-existing code finding (on code the change didn't touch) with no
question: it never blocks, and this PR never fixes
it. It may add a question per pre-existing security finding (the two most
severe on their own, the rest grouped as `Others`, once there are more than
three; three or fewer get a question each): `Separate PR (note it as a
follow-up)` · `Ignore it`. This PR never fixes a pre-existing finding. Each
answer's `AFTER` line is `autodev.py mark triage-<ID> --value separate|ignore`:
run the one for each answer the user gave. A `separate` finding is listed in
the PR body (published again before the PR is marked ready) and the final
report as a follow-up for its own PR; the pipeline doesn't open that PR.

The profile question (Phase 1, exit 5 from `next --repo`) has its own options:
`Looks right — save it for this repo` · `Looks right — use it for this run
only` · `Change something (tell me what)` · `Stop`. Each answer's `AFTER` line is
`autodev.py setup-answer save|run-only|change|stop --repo <repo> --task
"<task>"` (`change` with `--text` holding the user's words); the next `next
--repo` acts on it: save writes the saved profile, change has the profiler redo
the draft and asks again, Stop ends setup with nothing created (the ticket details
and the ask given on the first call are kept for the start-over command).

The gate-check question (Phase 1, exit 5 from `next --repo`, asked when a saved
profile's lookup finds a gate check's tool not adopted) has its own options:
`Keep them` · `Leave them out of this run` · `Stop`. Each answer's `AFTER` line is
`autodev.py setup-answer keep|drop|stop --repo <repo> --task "<task>"`; the next
`next --repo` acts on it: keep creates the run with every saved check (a kept check
that fails is first handed to the coder to make green, which may change the repo;
if it is still red, the run stops at the quality gate, stop 9, where the user can
sign it off), drop creates it without the flagged checks (the saved file is unchanged, so
the next run asks again), Stop ends setup with nothing created. When leaving them
out would leave no test check, only `Keep them` and `Stop` are offered, and a `drop`
answer is refused.

## Freshness: when a report no longer matches the code

Every report stamps the code it checked (`Tree:` lines, from `check-fresh.py
--print-tree`). A file the running app left in the worktree (recorded in
`.auto-dev/app-appeared.json`) is not part of that code: its appearing or its
deletion makes nothing stale. `next` and the Phase 6 commands run
`check-fresh.py` at these points; you never run it yourself.

| When | A stale report means | What happens |
|---|---|---|
| Start of Phase 6, nothing committed yet | the code changed outside the pipeline since the Build stage | the coder verifies it and the quality gate runs again before the first commit; the review then runs on the draft PR |
| `commit` | the code changed after its checks | re-checked as above, then committed |
| The ready-for-review gate | the code changed after the reviews | the coder verifies it and the quality gate runs again, then a review pass on the change; it is committed on top and the gate is asked again |
| Before a CI watch, a push or a gate (the PR branch's head), and before the main gate (`--ref origin/<branch>`) | someone pushed to the PR branch | no stop when the worktree's HEAD is that head already, or when the worktree is clean and behind it: `next` fast-forwards it; else stop (#16). Once the commits are in the worktree, the coder verifies them and the quality gate runs again, a review pass covers what they changed, `commit` verifies the new head, or commits the re-check's edits on top, and the run goes on: CI is watched on the new head and the gate is asked again. When the branch is still at the commit the run verified and pushed and only the worktree's branch was rewritten (a rebase or amend not pushed), stop (#16) asking the user to force-push it |
| The same check, stale twice running | the re-run didn't settle it | stop (#12) |

## Lookups

When you need a fact from source, a diff or a long artifact, ask `lookup`
instead of reading it. It answers only these kinds of question:

- where a symbol is defined or used;
- whether a file or diff contains something;
- what a section of a long artifact says;
- which files a change touches, and what each change does;
- what a piece of code does in a case you name.

Ask for a fact, never a verdict, and only to route the run or to answer
the user. Whether code is correct, safe or done, or what should change, is not
yours to settle (hard rule 2): run `next`, and the coder's verification and
the reviewer give that verdict from evidence. A lookup returns `OUT_OF_SCOPE` for a verdict
question. If you still need a fact, ask the question it suggests after `ask
instead:`, and pass the answer on as a fact, never as a ruling. To ask one:

1. `autodev.py brief lookup --set question='<the question>' --dir <artifact-dir>`
2. Spawn the agent it names with the prompt it prints.
3. Nothing to record: the next `next` you run records it.

## Codes

Each thing a run numbers has a code whose prefix names its kind, the same in
every artifact, report and gate, so a code means one thing wherever the user
reads or types it (`scripts/lib/codes.py` holds this list for the scripts). The
run's files and the scripts write a code bare (`C2`); what `next` shows the
user (a gate's summary, a stop's report) writes it with a `#` (`#C2`), which
sets it apart from words that look like one (a priority P1, an S3 bucket), and
ends with a key to the codes it uses: `Codes in this summary:` (or `report:`),
one `#<code>  <what it is>` line each. When you name a code to the user in your
own words, write it with its `#` and give a few words of what it is beside it
("#C2, the unchecked null in the export"). The user may type a code with or
without the `#`.

| Code | What it numbers | Defined in |
|---|---|---|
| P1 | a plan condition | PLAN.md |
| PS1 | a plan security/compliance criterion | PLAN.md |
| J1 | the reviewer's call on one of its findings | review/pass-<n>/JUDGMENT.md |
| C1 | a code-review finding | CODE_REVIEW.md |
| S1 | a security-review finding | SECURITY_REVIEW.md |
| M1 | a planted mutant | SPEC_EVAL.md |
| D1 | an item a gate asks you to decide on | the gate's summary |
| N1 | a condition a gate shows as not checked in the running app | the gate's summary |

D and N are numbered afresh each time a gate is asked (`scripts/lib/gate_view.py`
lays every gate summary out the same way: what needs a decision, what was not
checked in the running app, the checks, where to read more). `next` saves what
each one stood for. `autodev.py gate … --reason` and `autodev.py override …
--text` keep the user's words as they typed them and record a key to the codes
they name (a code typed with its `#`, any the run has; one typed without it,
only if the summary or report they answer showed it), and the worker that acts
on their words gets that key below them: `Codes in the user's words: #D2 = <the
item>; #P3 = <its words>`.

A run started before 5.3 numbered its conditions `1`, `2`, … and its criteria
`S1`, … in PLAN.md, and named their evidence files `C1.txt` and `CS1.txt`: the
scripts read those as P1 and PS1, so the run can be resumed.
