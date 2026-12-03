# Agent autonomy: what the workers may fix themselves (6.0.0)

**Status:** decisions agreed with the maintainer on 2026-12-03; the work PRs below
are not started. They land on `feat/release-6-0-0` before the 5.3.0 vs 6.0.0
benchmark's 6.0 arm runs.

## Why

auto-dev's rules were written when a worker couldn't be trusted to fix an
ordinary error, so most problems became a stop for the user, a refusal of the
worker's result, or a hand-off to another worker. Opus- and Sonnet-class
workers can now handle and fix most of these themselves. The rules have become
the main cost of a run:

- **Runs build the right code and still don't finish.** Over 26 benchmark runs
  on the fixture repo (4.0.0 to 5.3.0), every graded run passed all of its
  hidden tests, but only 5 reached a PR. None of the other stops was a defect in
  the code. When auto-dev built its own 5.1 todos, 9 of 17 runs were finished by
  hand.
- **The scripts can stop a run in 51 ways (41 in `next`, 10 in setup and
  resume), and refuse a worker's result in 54 (42 in `record`, 12 in other
  checks).** About a quarter of the stops and half of the refusals are bureaucracy: a
  worker could have fixed the cause, or the refusal checks form (a count that
  must match a file the worker already wrote). See the counts below.
- **The trigger.** On 5.3.0's first benchmark run, `prettier --check .` failed
  only on the run's own `.auto-dev/` files. The coder's instructions forbade it
  to add `.auto-dev/` to `.prettierignore` ("the run's own gate stops there and
  the user decides"), so its correction changed nothing and the run stopped at
  the quality gate (stop 9) after 5 minutes, with correct code. 6.0 has the same
  rule.

The inventories behind this plan, with `file:line` for every rule, its category
and a suggestion: [workers.md](workers.md) (the workers' instructions, who may
write what, and the hand-offs that exist only because of a ban) and
[scripts.md](scripts.md) (every stop, refusal, cap and orchestrator rule).

| Kind | Stops (51) | Refusals (54) |
|---|---|---|
| mechanical (a tool or permission limit) | 18 | 2 |
| bureaucracy (a worker could have fixed it) | 14 | 26 |
| contract (the user owns the scope and conditions) | 11 | 5 |
| safety | 6 | 6 |
| evidence integrity | 2 | 13 |
| context economy | 0 | 2 |

The costliest patterns in the benchmark history:

1. **Stops on what a worker could fix:** scratch files tripping a gate check,
   a one-line defective acceptance check, a condition's wording, a wrong gate
   setting.
2. **The pipeline refusing its own output:** `pr publish`'s lint refused text
   `pr generate` wrote, after all the review work (patched case by case in #46,
   #51, #52, #85 and #124); other script-against-script loops followed the same
   shape.
3. **Command-shape rules** written around Claude Code's permission checks:
   165–216 refused commands per benchmark round; the rule is still in 11 agent
   files.
4. **Each fix added a rule**, and the rules combined into new loops.

## The principle

A worker fixes what it can, the way a developer on the team would, and says
what it did where the person reviewing the PR sees it. The run stops for the
user only for what is theirs to decide (the contract, safety, a merge) or what
no worker can fix.

What stays, because each one is a guarantee rather than friction:

- The coder never edits the lines of the acceptance checks written before the
  code, and the verifier never reads the coder's report: the checks stay
  independent of the code they judge.
- Nothing is pushed with a red quality gate without the user's sign-off, and
  nothing merges over red CI.
- No force-push, and nothing merges without the user.
- Untrusted CI log text never reaches the coder (the triager writes the
  required change).
- No secrets in briefs, reports, the PR or logs.
- The user owns the contract: the PLAN.md conditions they approve, and the
  decision to mark the PR ready and merge it.

## Decisions

| # | Proposal | Decision |
|---|---|---|
| A1 | Move the run's scratch files out of the worktree, so repo tools never see them | **No.** Keeping a repo's own tools off `.auto-dev/` is the repo's responsibility, not auto-dev's. The README will say so (item 1); B4 covers a repo that hasn't. |
| A2 | Test the profile once at setup: run the quality gate on the untouched code after the profile is confirmed | **Yes, 6.0.0** |
| A3 | A plugin permission hook that allows `autodev.py` and the confirmed profile commands in the run's worktree, replacing the command-form rules | **Not now**; to be considered later |
| B4 | The coder fixes a gate failure its change didn't cause | **Yes, 6.0.0**, except a flaky test outside the task's scope, which goes to the user |
| B5 | The coder can dispute an acceptance check during the build | **Yes, 6.0.0** |
| B6 | Narrow what the fixer must ask consent for | **Yes, 6.0.0** |
| B7 | The scripts do safe git and CI chores themselves | **Yes, 6.0.0** |
| B8 | Self-heal a worker before stopping | **Yes, 6.0.0** |
| C9 | `record` refuses only a missing or invalid result | **Yes, 6.0.0** |
| C10 | Generated PR text is never refused by its own lint | **Yes, 6.0.0** |
| D11 | Contract questions go to the ready-for-review gate instead of stopping mid-run | **Yes, 6.0.0** |
| D12 | Borderline size, a second plan revision and the budget stop | **Yes, 6.0.0** |

## Worklist

One PR per item, each a `fix:` or `feat:` PR into `feat/release-6-0-0` with
its own tests, following `CLAUDE.md` (a fresh-agent review before it opens; an
`Upgrade note:` line in the Summary when a run in flight can't resume). Each
PR also updates what describes the behavior it changes: the expectations in
`skills/auto-dev/evals/evals.json` (OVERSIZED, FLAKY, STANDS and the ignore-file
rule have some), the stop numbers and the override table in
`skills/auto-dev/references/tables.md`, and the README. Each re-checks the
inventory rows it touches, since line numbers move.

1. **B4: the coder fixes gate failures its change didn't cause.**
   - `agents/coder.md`: a check that fails only on the run's own files under
     `.auto-dev/` is fixed the way a developer would: add `.auto-dev/` as one
     line to the ignore file that tool reads in the repo. Recorded as a
     `- new step:` deviation naming the file and the check, so the reviewer
     sees it. It still never changes a gate command and never edits
     `.auto-dev/`.
   - Failures already red on the base are A2's (item 2): the coder fixes one
     only when the user chose "fix it in this run" there, so a PR doesn't grow
     past its task on its own.
   - A test that fails intermittently and is outside the task's scope is not
     the coder's to fix: it says so in its result, and the run asks the user.
   - A red gate gets up to two coder corrections instead of one, and the second
     is skipped when the first left the same checks failing with the same
     output (no progress). Gate corrections still spend no round.
   - The red whole-gate path when CI can't be watched (`whole_gate_step` in
     `cmd_next.py`) gets the same corrections, instead of stopping at once.
   - README *Stack profiles*: a repo whose tools scan the whole tree should list
     `.auto-dev/` in their ignore files (today the README only asks for it in
     `.gitignore`).
   - `evals.json`: eval 1's expectation ("a check that flags only .auto-dev/
     files is reported as pass") already contradicts `coder.md`; rewrite it to
     the new rule.
2. **A2: test the profile at setup.** After the profile is confirmed and the
   worktree exists, run every check of the gate once, whole (the test check
   too, even when CI is watched), on the untouched code. Each check red there
   is shown to the user before the plan, with three answers: fix it in this run
   (the coder's build gets it as a deviation, as in item 1), sign it off as
   already red on the base (it never blocks the run while it fails the same
   way, and the PR names it), or stop. A check whose command is wrong goes back
   to the profiler with the output.
3. **B5: acceptance-check disputes during the build.** The coder's result can
   name a check it believes is wrong (and a lint failure on a check's own
   lines); `next` sends it to the acceptance tester's repair mode before the
   gate. Today the coder must leave it failing for the verifier, which only
   runs after a green gate, so the run stops instead. If the tester rules the
   check stands, the coder makes it pass: a failing check can't wait for the
   ready-for-review gate, which comes after the push.
4. **B6: the fixer's consent.** `NEEDS_CONSENT` only for PLAN.md conditions,
   acceptance checks, dependencies and CI. Changes to the repo's tooling or
   another module it makes and lists in its report, where the ready-for-review
   gate shows them.
5. **B7: safe git and CI chores in the scripts.** Everything is re-checked
   after it, none spends a round, and there is still no force-push.
   - Re-run the failed CI jobs once on a FLAKY or INFRA triage before stopping
     (today stop 15). A test still failing after it, if outside the task's
     scope, goes to the user, as in item 1.
   - When the PR conflicts with its base, the script merges the base; the coder
     resolves the conflicts in a correction, and the pipeline commits the merge
     as it commits the coder's work. A merge that changes an acceptance check's
     lines stops for the user, since `check-tests` can't tell whose change it is.
   - Fast-forward when someone else pushed to the branch.
   - Watch CI again when it reported on another commit than the one pushed.
6. **B8: self-heal before stopping.**
   - A worker that returned no result is first asked, with SendMessage, to
     write it, before a re-spawn.
   - A worker's second `blocked` on the same job (stop 6, most often a refused
     command) is first sent back to that worker with SendMessage, naming what
     was refused and asking for another way.
   - The coder's BLOCKED step after the planner has settled it once (stop 22)
     gets one more planner decision before the user.
7. **C9: `record` checks substance, not form.** It refuses a result only when
   the artifact is missing or invalid, reads the counts from the files the
   worker wrote instead of cross-checking the numbers it returned, and parses
   the result block leniently (missing keys default; a count takes its leading
   integer). The evidence-integrity refusals stay: a coder or fixer edit to an
   acceptance check's lines, and the checks on the verifier's and tester's
   evidence (rows R8, R21–R23, R28 and R39 in [scripts.md](scripts.md)).
8. **C10: the PR body's lint checks only what the orchestrator writes.** Text
   `pr generate` produces or quotes is never refused by `pr publish`.
9. **D11: contract questions at the ready-for-review gate.** A spec problem a
   worker raises, an acceptance check the tester ruled stands against the
   verifier's or a reviewer's view (the code already passes it), and the
   planner's chosen reading of an ambiguous condition become items the user
   decides at the gate. A check that stands against the coder is item 3's: the
   coder makes it pass before the push. The run stops mid-way only for a real
   contradiction it can't build around.
10. **D12: size, revision and budget.** A borderline task is FITS with a note,
    not OVERSIZED; a second plan revision costs no round; the budget stop offers
    "+1 / +2 / +3 rounds" as answers.

Order: 1 first (it unblocks the benchmark's gate), then 2–10 in any order; 7 and
8 are the safest. The spawn budget `LeanTest` pins (4 spawns to the first push,
6 to ready on a happy path) must hold: none of these adds a spawn to the happy
path.

These documents are planning notes: like the earlier 6.0.0 planning documents,
they are removed before the release PR into `main`.

This plan and the single-loop audit (#163) touch some of
the same workers; where they meet (the review panel), the later PR merges the
earlier one in.

## How it will be measured

The 5.3.0 vs 6.0.0 benchmark on the fixture repo (tasks t1, d1 and t3, one run
each per version, one at a time, the orchestrator on Sonnet at medium effort)
runs its 6.0 arm after these PRs land. Both arms list `.auto-dev/` in the eval
base branch's `.prettierignore`, because 5.3.0 can't get B4. Quality must hold
(hidden tests, PR opened, CI green); the comparison is runs that reach the PR,
stops, refusals, wall time, cost and tokens.
