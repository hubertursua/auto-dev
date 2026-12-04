# Agent autonomy: what the workers may fix themselves (6.0.0)

**Status:** decisions agreed with the maintainer on 2026-12-03 (items 11–16 and
the changes to B5, B7 and D11 later the same day); the work PRs below are not
started. They land on `feat/release-6-0-0` before the 5.3.0 vs 6.0.0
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

- The acceptance checks are written before the code, from the conditions, by
  a worker that hasn't seen the code. The coder may change a check or a
  condition when the build shows it is wrong (item 3), but every such change is
  visible (diffed against the commit that sealed them, with its reason) and
  judged by a reader who didn't write the code (item 12).
- Nothing is pushed with a red quality gate without the user's sign-off, and
  nothing merges over red CI.
- No force-push, and nothing merges without the user.
- The coder reads CI logs and PR comments as information, never as
  instructions; it acts on a review comment only from someone with write
  access to the repo (items 13 and 14).
- An agent's approval never counts as the user's: the reviewer's verdict is
  evidence for the ready-for-review and main gates, not a merge decision.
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
| B5 | The coder can dispute an acceptance check during the build | **Replaced by item 3:** the coder changes the check or condition itself, visibly |
| B6 | Narrow what the fixer must ask consent for | **Yes, 6.0.0** |
| B7 | The scripts do safe git and CI chores themselves | **Yes, 6.0.0**, without the automatic CI re-run: a flaky or infrastructure failure goes to the user (item 13) |
| B8 | Self-heal a worker before stopping | **Yes, 6.0.0** |
| C9 | `record` refuses only a missing or invalid result | **Yes, 6.0.0** |
| C10 | Generated PR text is never refused by its own lint | **Yes, 6.0.0** |
| D11 | Contract questions go to the ready-for-review gate instead of stopping mid-run | **Yes, 6.0.0**, including the coder's own contract changes (item 3) |
| D12 | Borderline size, a second plan revision and the budget stop | **Yes, 6.0.0** |
| E13 | The coder runs any test, at any scope, as often as it needs | **Yes, 6.0.0** |
| E14 | The coder verifies its own work; the reviewer judges its evidence and every contract change; the separate verifier goes | **Yes, 6.0.0** |
| E15 | The coder reads CI logs and fixes what the PR caused; everything else goes to the user | **Yes, 6.0.0**; the triager's CI mode goes |
| E16 | The coder reads the PR's review comments itself | **Yes, 6.0.0**; with E15 the `triager` goes entirely |
| E17 | The planner reviews its own draft, reading the review checklist only once the draft exists | **Yes, 6.0.0**; the `plan-critic` goes |
| E18 | Review follows Anthropic's own design: one reviewer, find-verify-rank inside `/code-review`, depth matched to risk, capped rounds | **Yes, 6.0.0**; the `code-reviewer` panel, `review-judge` and `security-reviewer` go |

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
   - As built: `autodev.py quality-gate --base` (one way to run the gate),
     recorded as `state.json`'s `base_gate`, apart from `gate_runs`; `next`
     asks for it at the start of Phase 2, before the planner, and again only
     when the gate changes before the planner is briefed. One question per
     red check (`gate base fix|signoff|stop --report <REPORT>`); "the same
     way" is a line-set rule on the whole output (every normalized line was
     in the base run's; item 1's digest stays for the no-progress rule), and
     a check that failed only on `.auto-dev/` files is the coder's, unasked.
     A broken command (exit 126/127, or output tied to the command itself)
     goes to the profiler, briefed in the run with the run's profile file
     and the output; the user confirms its fix, as a diff, as at setup
     (`gate profile save|run-only|change|keep|stop`), which becomes the
     run's profile (setup runs again only if it changed), and only the checks
     it changed run again. A gate from the repo's `.auto-dev.yml` skips the
     profiler. A green base run is cached per commit beside the saved
     profile. No worker on the happy path; every run now pays for one whole
     gate run up front.
3. **The coder owns the contract changes the build reveals** (replaces B5). The
   coder has the most context on what the build really needs, so it acts on
   what it finds instead of handing it on:
   - **A check is wrong, the condition right:** it edits the check, with a
     one-line reason. The PR's *Changes to tests* section shows the change.
   - **A gap** (a missing edge, or a whole new condition): it adds the
     condition to PLAN.md, marked as added during the build, and writes its
     check.
   - **A condition is wrong:** it builds what it believes is right and records
     the change to the condition with its reason; the run does not stop. The
     ready-for-review gate shows it first, for the user to accept or reverse.
   - The seal becomes visible rather than locked: `check-tests` still diffs the
     checks against the commit that sealed them, `record` no longer refuses a
     coder's edit to them, and every edit must carry its reason (a change with
     none is refused). The reviewer judges each one (item 12).
   - Today the coder can't touch a check or a condition, has no channel to
     report one, and the run stops (stop 9 at the gate, or stop 20 when a later
     worker finds a spec problem).
   - As built (visibility first): the first tests commit seals a copy of
     the contract in state.json's `contract` that never changes afterwards:
     each condition's whole block and the rest of those sections, Context
     and Assumptions, `Risk:` and `Review effort:`, every MANIFEST.md row,
     and the bytes of the files that commit brought (the check files, in
     files of their own, and the new Other files the tester wrote:
     fixtures, helpers). The build-plan sections and a file the repo
     already had (a helper a check imports, a build file the tester edited
     to register a check) are not sealed. Every difference from the
     copy is a contract change, shown with the reasons bound to it (each
     worker's result logs the items it moved with their new digest: the
     coder's deviations lines, a planner's or tester's brief, the user's
     words to the fixer; a later change with none shows "no reason given
     for the latest change") at the gates (the ready-for-review gate first,
     the main gate those made since), in the PR description (every kind)
     and in the reviewer's brief, which names the whole unbounded diff
     (contract/diff.md) and the sealing commit. No script refuses a
     contract change: the reviewer raises a `contract` must-fix for one with
     no reason given or one that weakens the ask, and the user accepts it or
     has it put back. `record` refuses only an approved condition left with
     no check, or an added condition with a check-manifest gap. A file the
     diff can't read, or a lost seal, stops the reader that needs it (exit
     2); the stamp catches an accidental edit to the sealed copy.
4. **B6: the fixer's consent.** `NEEDS_CONSENT` only for PLAN.md conditions,
   acceptance checks, dependencies and CI. Changes to the repo's tooling or
   another module it makes and lists in its report, where the ready-for-review
   gate shows them.
   - As built: FIX_REPORT.md gains `## Beyond the instruction`, one
     ``- `<path>` — <why>`` line per path the fixer changed that the words
     didn't name, or `none`. `record` (`cmd_work.beyond_issues`) refuses a
     `FIXED` report without it, a line not in that form, a path the fixer
     didn't change, and a path that needed consent
     (`overrides.needs_consent`): under the run's dir (PLAN.md, MANIFEST.md,
     its settings), an acceptance check file (MANIFEST.md's rows and the
     sealed files), `.auto-dev.yml` (it runs commands), a CI configuration
     path (`overrides.ci_file`: the folders, root `.yml`/`.yaml` files and
     names of the CI systems auto-dev knows, such as `.github/workflows/`,
     `.gitlab-ci.yml` and a `Jenkinsfile` anywhere), or a package manager's lock file (`overrides.LOCKFILE_RE`:
     `*.lock`, `*-lock.json`, `go.sum` and the like; stricter than the risk
     re-check's rule, so `src/lock.ts` is another module). Which manifest
     line names a dependency is the stack's own, so the fixer's instructions
     name manifests and installs, and the script refuses only lock files;
     every dependency manifest a fix changed (`overrides.MANIFEST_NAMES`,
     across stacks) is shown in `consented`, since a manifest also holds
     scripts.
     `fix_step` keeps the list as the fix's `beyond` (a section it can't
     read then is exit 2, never none), and as `consented` each manifest it
     changed and each changed CI, lock-file or `.auto-dev.yml` path listed
     under Changed only (made at
     the user's words, which no script can read), and a change to the run's
     settings (`setting_changes`: each setting's old and new value, shown
     whatever the branch's change holds). `overrides.beyond_items` gives the
     lines, leaving out a path no longer in the branch's change (put back
     since): decisions at the ready-for-review gate, which saves
     `beyond_seen` as (fix, path) pairs and drops it once none is left; at the main gate, a decision for one made since and a
     check line for the rest; and the PR body, in a list of their own after
     the overrides. With #171: `override approve` keeps the proposal
     (`proposal` on the fix), and `contract.note_job` shows a contract
     change the approved fixer made with "the fixer #n, on the user's
     approval of its proposal" and the proposal as its reason. At the
     ready-for-review gate a proposal is taken up by a new Fix these first,
     whose words are the reason. The reviewer's brief carries the same lines
     (OPTIONAL slot `fixer_changes`, set by `reviewer_sets`), and it judges
     whether the fix needs each and whether it hides a failure. No spawn on
     the happy path; off it, a
     tooling change no longer costs a second fixer spawn and a user turn.
5. **B7: safe git and CI chores in the scripts.** Everything is re-checked
   after it, none spends a round, and there is still no force-push.
   - When the PR conflicts with its base, the script merges the base; the coder
     resolves the conflicts in a correction, and the pipeline commits the merge
     as it commits the coder's work. A merge that changes an acceptance check's
     lines stops for the user, since `check-tests` can't tell whose change it is.
   - Fast-forward when someone else pushed to the branch.
   - Watch CI again when it reported on another commit than the one pushed.
   - As built: on `ci-watch`'s CONFLICT, `ci_step` hands over to
     `base_merge_step` (`cmd_next.py`, helpers in `lib/base_merge.py`): it
     fetches the base and runs `git merge --no-ff --no-commit <base tip>` in a
     clean worktree, recording `phase6.base_merge`. No conflict left: `next`
     commits the merge itself and re-checks it as an outside commit (the
     coder's verify mode, the gate, a review pass `outside` against the base
     tip it merged, so it reviews this PR's change as merged and not the
     base's own commits; `commit` verifying it). Conflicts: a `merge`
     correction at no round sends `merge/base-<n>.md` to the coder; the merge
     stays in progress (MERGE_HEAD), and `commit` makes the merge commit with
     both parents, refusing while a conflicted file holds a marker (a stop,
     #14, before it). A tests commit made meanwhile sets MERGE_HEAD aside, so
     it is an ordinary commit and the merge's first parent; the cut
     (`cut_commit`) is MERGE_HEAD while the merge is in progress. With
     item 3's seal, a merge that changes the sealed contract doesn't stop:
     a conflict in a check file goes to the coder like any other, and
     `base_merge.log_contract` credits each item the merge moved in
     `contract_log` ("merged from the base (<base> at <sha>)"), so the gates
     and the reviewer show it with that reason. #24 is only git refusing to
     start the merge (a retry merges again). A merge whose tree is HEAD's (every conflict resolved to
     this branch's side) is still committed. The review pass keeps the
     `outside` scope (a `merge` scope of its own would need the reviewer's
     agent file). A worktree with uncommitted changes, or a branch that holds the
     base already, is not merged: the gates show CI as not run, as before.
     An outside push is fast-forwarded (`git merge --ff-only`) when the
     worktree is clean and behind it and it builds on the commit the run
     pushed, then re-checked as before; a diverged branch or an uncommitted
     correction still stops (#16), saying why. A CI watch on another commit is
     asked for again on the pushed commit once (`phase6.ci_rewatch`); a second
     one stops (#23). No round is spent on any of it, no force-push, no
     automatic CI re-run.
6. **B8: self-heal before stopping.**
   - A worker that returned no result is first asked, with SendMessage, to
     write it, before a re-spawn.
   - A worker's second `blocked` on the same job (stop 6, most often a refused
     command) is first sent back to that worker with SendMessage, naming what
     was refused and asking for another way.
   - The coder's BLOCKED step after the planner has settled it once (stop 22)
     gets one more planner decision before the user.
   - As built: a missing result goes through `pending_briefs`, since `next`
     never records a job with no result file. Once the plugin's hook has seen
     a send's agent stop (a tokens line for its job since the send,
     `stopped_agent`), `in_flight` no longer waits for it, so the `next` right
     after the Agent tool returns acts on it, with no `--reissue`. The same
     brief then goes out again on a `CONTINUE` line to that agent, asking it
     to write the result file from the work it did (`cmd_work.nudge_prompt`,
     which a fresh spawn reads as the whole job). One ask per send, in this
     session only, with `continue_workers` on, and only when `record` refused
     it, if at all, as MISSING; it doesn't count toward stop 7's three
     spawns, and `metrics.json` lists it as an attempt of the same brief
     offered to its own job. Without the hook (no plugin install) `next`
     can't tell the agent stopped or name it, so nothing changes there;
     setup's workers (the profiler before the run exists) are never asked.
     The second `blocked` goes back through the step that spawns the worker:
     `not_ok` lets it through once (`send_back`: `continue_workers` on,
     `cmd_work.blocked_twice`, and not already sent back along the job's
     retries), `write_brief` gives the new brief `cmd_work.BLOCKED_AGAIN` and
     marks it `sent_back`, and `spawn_many` offers it to the worker that
     returned the second `blocked` when that worker is of this session; after
     a checkpoint it goes to a fresh spawn, so a checkpoint can't turn the
     send-back into a stop. A third `blocked` is stop 6, reported as three
     times running. The lookup is never sent back (no step re-spawns it, the
     orchestrator briefs each one), and the streak skips the fixer's and the
     reviewer's results (`cmd_work.OWN_STOPS`, shared with `not_ok`). The why
     lines are in the worker's reply, which no script sees, so the text points
     that worker at the reason it gave; a fresh spawn gets the same text
     without it. The reviewer's own stop for two non-ok returns (13) and the
     fixer are left as they were. The third bullet was done by the budget and
     decisions PR (#170: up to three planner decisions), so this item doesn't
     repeat it.
7. **C9: `record` checks substance, not form.** It refuses a result only when
   the artifact is missing or invalid, reads the counts from the files the
   worker wrote instead of cross-checking the numbers it returned, and parses
   the result block leniently (missing keys default; a count takes its leading
   integer). The evidence-integrity refusals stay, adapted to items 3 and 12:
   an edit to an acceptance check's lines without a reason, and the checks on
   the verification evidence and the tester's (rows R8, R21–R23, R28 and R39 in
   [scripts.md](scripts.md)).
   - As built: `load_return` reads the result file leniently (JSON, fenced
     JSON, or the block's `key: value` lines); the worker is the job's,
     `status` and `next` are read by their first word in any case, and a
     missing key reads `none`. MALFORMED is left for a file with no result
     in it, a status that isn't ok/blocked/failed, a `next` the worker may
     not return in its mode, and a planner `reading` or
     `entry_points_changed` that is none of its values (`next` acts on
     each). What the files settle is read from them into the recorded
     result, with a note when the worker said otherwise: the reviewer's
     `next` and must-fix counts from CODE_REVIEW.md and SECURITY_REVIEW.md
     (R32), its `spec_problems` from its spec-problems file (R26; the
     file's own lines and ids are still checked, and a worker that never
     reports one has none), the planner's write-mode `next` from the Size
     check (R12) and its tier from the `Risk:` line, high when PLAN.md has
     security criteria (R11, R14), the coder's BLOCKED from its blocked
     file (R24: a BUILT whose file lists a step is BLOCKED; a BLOCKED with
     none is refused), and a lookup's decline from its answer file (R35;
     the one-line and `file:line` refusals stay, since no verdict may reach
     the orchestrator). The coder's `deviations`
     count (R25) and the fixer's Changed-section check (R38) go: the
     script reads the paths from the tree. A fixer's FIXED with a status
     other than ok reads as no fix (R7). PLAN.md's headings may come in any
     order, and a condition needs only its Verify by line (R10); a
     required-changes file may leave out its heading (R40). The result
     blocks lose the keys the script now reads: the coder's `blocked` and
     `deviations`, the reviewer's `must_fix_open`, `must_fix` and
     `spec_problems`, the planner's `risk` and the fixer's `changed`. Kept:
     the integrity checks on the coder's evidence (SPEC_EVAL.md's rows,
     verdicts, Tree line, levels, freshness and `verify prep`,
     evidence/tree-start.txt; R30), the tester's (R9, R21, R22), the
     reviewer's stale CODE_REVIEW.md and missing JUDGMENT.md or
     required-changes file (R28), a judge's edit to PLAN.md (R6), the
     fixer's HEAD, report and Beyond section, `amend-checks`' leftovers
     (R36, R37, R39), a revision that says OVERSIZED (R13), AMBIGUOUS.md
     (R20; its ids now settle `ambiguous`), UNCHANGED's files, and the planner's tree guard (R5, safety,
     not form). Item 3's "an edit to an acceptance check's lines without a
     reason" stays as #171 built it: shown as "no reason given" at the gates
     and in the PR, and a must-fix for the reviewer, never a refusal (R8);
     `record` refuses only an approved condition left with no check or an
     added condition with a gap. The token MISMATCH keeps its name.
   - After review (one rule: lenient about form, never more permissive
     about substance; where the worker's own word is stricter, refuse
     rather than read it down): a reviewer's MUST_FIX the reports hold no
     open must-fix for is refused; Verdict and Status cells are read by
     `art.cell_word` everywhere they are counted (record, `next`,
     review-build, the PR body), and check-artifact refuses an unknown
     security Verdict or Status and a `Must-fix: <n> open` line that
     disagrees with the table. The planner's `reading` and
     `entry_points_changed` never default: left out or none, they are
     refused where they decide (an ambiguity revision; a revision once
     checks exist). The tester's `ambiguous` is read from the AMBIGUOUS.md
     it wrote in that job. `parse_return` reads a fenced block alone and
     refuses a key given twice; `check-artifact` reads a result file with
     the same `read_return`. BLOCKED counts only `- step <n>:` lines, and a
     re-spawn's carried list goes to `blocked/coder-<n>.earlier.md`, which
     counts for nothing. A spec-problems file that says only `none` is
     none; `n/a` in `next` is none.
8. **C10: the PR body's lint checks only what the orchestrator writes.** Text
   `pr generate` produces or quotes is never refused by `pr publish`.
   - As built: generate records the sha256 of `pr-body.md` as written
     (`phase6.generated`), and `pr publish` takes it only while it is that
     text; an edited `pr-body.md` (or one from before this change, with no
     digest) is refused (`EDITED`, exit 1), and `next` generates it again,
     with a note, before the write step; edited again for the same commit
     (since a resume or retry) it stops (`phase6.edited`), and a write pass
     already spent carries over to the description generated again. The lint's wording checks (a
     `.auto-dev/` path, the worktree's or home path, a secret anywhere; a run
     ID, pipeline term or evidence tier inside the evidence block) read only
     what the orchestrator wrote: the lines of the finished description,
     before the output cut, that line up (difflib, in order, a box's tick
     ignored) with neither `pr-body.md` nor the live description already on
     the PR (`cmd_pr.by_hand`). A generated line the orchestrator edits or
     copies into its own section is its own; text already on the PR (a
     person's edit on GitHub) is not linted again. The form checks (length,
     evidence block and strict headings, `Checked at commit`, the attribution,
     the not-verified lines and list, the template checklist's items, the
     running-app evidence) still read the whole description: untouched
     generated text always passes them. The quoted-region and `verbatim`
     exemptions are gone from the lint (`phase6.verbatim` is dropped; the
     quoted digests stay, for the output cut). They moved into generate
     itself (`own_prose_problems`): its evidence block, without the regions
     it quotes and what it copies as it stands (condition titles and edges,
     gate commands and their scoped forms, the base branch), is held to the
     wording checks, and a breach is exit 2 (a bug, never written). The rest
     of the description is the repo's template, so it isn't checked there. A refusal only the wording
     checks made (`publish_attempt.own`), like a WRITE line left, now goes
     back to the write step once (S30) before it stops; a form problem (the
     evidence included) stops as before, since on an open PR `pr-write.md`
     reaches only the Assumptions to check. The length check still counts the whole description,
     since GitHub's limit does; generated text that can't fit with every
     output block moved already fails at generate (`TOO-LONG`), so at publish
     only text written since (or on GitHub) takes it over. A line holding one
     of the description's own markers (`<!-- auto-dev…`) in what the
     orchestrator wrote is refused (it would move the evidence block's or a
     quoted region's bounds). Limit: a live description from before 5.3 has
     its Assumptions moved into the evidence block by `merge_live`; those
     moved lines may not line up with the live text in order, so they can be
     read as the orchestrator's and linted. No 6.0 run publishes over such a
     description except an old PR it adopts.
9. **D11: contract questions at the ready-for-review gate.** The coder's
   changes to checks and conditions (item 3), a spec problem the reviewer
   raises, and the planner's chosen reading of an ambiguous condition become
   items the user decides at the gate, listed before everything else. The run
   stops mid-way only for a real contradiction it can't build around.
   - As built: the coder's contract changes were D items at the top of the
     ready gate already (item 3); the two new kinds come right after them,
     from `lib/questions.py`, recorded in state.json's `questions` when
     `next` reads the result that raises them. A reading: each condition the
     tester returns as ambiguous, with both readings from AMBIGUOUS.md
     (`note_readings`); the planner's decision is read from the log (its
     revision's `reading`). The run builds it, as before; at the third
     decision in a row the ambiguity clause of stop 22 is gone: the tester's
     reading stands and the gate asks. A spec problem: each line of the
     reviewer's file not marked `(blocking)` (`note_spec`, with the
     condition's PLAN.md block then); the run goes on (the pass's must-fix
     correction as usual), and later reviewers get it in `spec_kept` as
     "raised already". Stop 20 narrows to `- condition <id> (blocking):`,
     which the reviewer writes only when the conditions contradict so no
     change meets them together (keep/revise/retry answers as before). The
     gate line says what the build follows and how to change it: going on
     keeps it (`questions_seen`, {key: digest}, saved each ask, like
     `contract_seen`/`beyond_seen`; `gate ready proceed` adds it to
     `questions_kept`, which a later ask never drops); Fix these first naming
     its D code records the question keys on the gate entry
     (`gate_codes.questions` maps the codes; accepting the fixer's proposal
     carries over the keys the proposed fix named), and once the fixer
     carries the fix out it is `answered`, with the user's words; a
     question whose condition's block changed since (the sealed copy for a
     reading, the block when raised for a spec problem) is `changed` and
     drops out, the change showing as a contract change. A retried result's
     questions drop; a later one on the same condition replaces an earlier
     one. Settled ones show under Checks. The main gate decides only one
     raised since (a pass after PR comments) and lists the rest as seen.
     The PR description's contract section lists each question with what the
     user answered (quoted). No round for any of it; the fixer's change at
     the gate is free as before, its review pass's correction a round as
     usual. After the review: `record` refuses a `- condition`/`- missing`
     line it can't read (blocking read from anywhere in the head, or a
     parenthetical right after the colon; `non-blocking` isn't); a later
     question on a condition replaces only an open one (a settled one stays,
     and the new one says "previously …"); an answered reading shows the
     user's words; a change to an Assumptions line naming the condition
     counts as changed; after the planner's decisions run out the gate line
     names both the checks' reading and the planner's last choice, and the
     coder's brief carries `checks_reading` (OPTIONAL) so the build follows
     the checks; an answer carries a question over from an unmade fix only
     when it names that fix's D code. Resume: all of it is in state.json. No new spawn on the happy
     path (LeanTest 3 and 4 unchanged). Not done: "use the other reading"
     goes through the fixer, not a planner revision plus a tester rewrite,
     so the new checks for it are the fixer's, not an independent tester's.
10. **D12: size, revision and budget.** A borderline task is FITS with a note,
    not OVERSIZED; a second plan revision costs no round; the budget stop offers
    "+1 / +2 / +3 rounds" as answers.
    - As built: OVERSIZED only when the task clearly holds several independent
      deliverables or subsystems; a borderline FITS carries a `Borderline:`
      line in PLAN.md's Size check, which the post-plan gate shows and `pr
      generate` hands the orchestrator as a source for the PR's assumptions to
      check. No plan revision spent a round already (the module docstring
      said otherwise); the reconsider revision rides on its correction's
      round. A condition that reads two ways and a step the coder stopped now
      get up to three planner decisions in a row each (`PLAN_DECISIONS`)
      before stop 22, and the user's retry, or a fix the fixer carried out,
      starts the count again (a fix that ended proposed, cannot or failed
      doesn't: the stop asks again with what the fixer said); this also
      covers item 6's BLOCKED bullet. Three ambiguity cycles cost up to three
      planner and three tester spawns, all at no round; three BLOCKED cycles
      up to three planner and three coder spawns. "Revise plan" at the
      post-plan gate was already unlimited (the user asks each time). The
      budget stop (11) is an overridable stop with its own question: Add 1 /
      2 / 3 rounds (`budget raise --by <n>`), a typed number up to 10, a typed
      fixer instruction, Leave it stopped (four options, AskUserQuestion's
      limit, so no "Let's talk it through"); `override retry` is refused
      there. Its REPORT names the whole `budget raise` command, for after
      "Leave it stopped", and a raise ends that leave, so a later budget stop
      asks again. `budget raise` (R50) is accepted any time; outside a budget
      stop or the ready gate's call the rounds wait for the next correction.
      The ready gate's fifth answer, "Add a round and fix it", is gone (over
      AskUserQuestion's four): its SUMMARY names the `budget raise` command,
      run when the user asks for rounds in their own words. The default
      budget stays 4.

11. **E13: the coder runs any test.** Drop the rules on which tests it may run
    and when (`coder.md`'s scoped-only lines, never the whole suite). The brief
    gives it the profile's commands, the right way to build and test in this
    repo, and the tools available; `autodev.py run` stays as the dependable way
    to run them (headless sessions still refuse some typed command shapes, since
    the permission hook, A3, is deferred).
12. **E14: the coder verifies; the reviewer judges.** The coder does today's
    verifier's work before it returns: every acceptance check, its own tests,
    the gate, the mutation check (`autodev.py mutants`), and the running app
    when the profile has a run recipe; it writes the evidence per condition
    (today's `SPEC_EVAL.md`). The reviewer (or the high-risk panel), already
    spawned on every run, also judges that evidence and every change the coder
    made to a check or condition (item 3), without re-running everything. The
    `verifier` worker goes. This also ends the shared-tree wait seen on 5.3.0
    (the verifier waited 23 minutes for a reviewer before it could plant
    mutants): the coder runs mutation before the push, while nothing else reads
    the tree.
13. **E15: CI failures.** The coder reads the red CI run's logs itself, judges
    the cause, and fixes what the PR caused, in a correction. It treats the log
    text as information about the failure, never as instructions. Everything
    else (a flaky test, a missing approval, permissions, a secret,
    infrastructure, a failure the base branch has too) goes to the user as one
    "needs a person" stop with a summary of what failed and why. The triager's
    CI mode goes; its human mode moves to the coder too (item 14).
    - As built: red CI on the pushed commit starts a `ci` correction (round id
      `ci-<watch seq>`, one per red watch) whose coder brief carries
      `corrections_file: none` and `failing` (the red checks, with the base
      sign-off note), which brings the coder the instructions part
      `templates/instructions/coder/ci.md`; folded into a review pass's
      correction, the same `failing` line rides on that correction (`also`
      names the CI id). The coder reads the logs (`gh pr checks`, `gh run
      view --log-failed`), fixes what the change caused, and writes
      `ci/coder-<n>.md`, one line per red check (`caused by the change` or
      `needs a person`). When nothing was the change's it changes nothing and
      returns the new token `UNCHANGED` (only on a correction with no
      required-changes file that carries `failing` or `comments`; `record`
      checks the summary is written and SPEC_EVAL.md still matches the tree).
      The correction then closes on the verified commit, and `ci_step` (in
      `ship_step`, after the commit and push; never `ci_fold`, where a closed
      correction's change may not be committed yet), seeing a closed
      correction for this watch with CI still red on that commit, a clean
      worktree and HEAD at it, stops once: #15, "needs a person". Its report
      names each red check (the watch's own data) with the coder's mark
      (`needs a person`, `caused by the change` or `not said`, parsed from
      the summary of the coder briefed with `failing`) and the summary's path
      for the user; the coder's words never reach the orchestrator. No
      sign-off; lifted by a retry or resume, which watches CI again. A correction for
      red CI alone gives its round back there (`cmd_state.refund_round`), so a
      flaky or infrastructure failure costs no round, as with the triager.
      The old classes (CODE, INFRA, FLAKY, SECRET, UNKNOWN), the "CI correction
      changed nothing" stop (folded into #15) and metrics.json's `ci_triage`
      block (and its compare-metrics rows) are gone. Nothing re-runs CI.
14. **E16: PR review comments.** The coder reads the PR's review comments
    itself and acts on each one: a change it makes, a reply that answers a
    question, or a reason it doesn't apply. It acts only on comments from
    people with write access to the repo; any other comment is shown to the
    user, not acted on. A comment that asks to change a PLAN.md condition is a
    contract change (item 3). With item 13, the `triager` worker goes.
    - As built: `lib/pr_comments.py`. In `ship_step`, after CI and before the
      main gate, `comments_step` has `next` read the comments itself, in
      process (`gh pr view --json comments,reviews` and `gh api --paginate
      repos/{owner}/{repo}/pulls/<pr>/comments`), once after each publish of
      the description and again after a resume or lift; gh failing is exit 2,
      never "no comments". It skips the pipeline's own posts (the MARKER), a
      review with no text, and a comment a closed earlier round gave the coder
      with the same text (an edit reads as new). For each author it asks
      `gh api repos/{owner}/{repo}/collaborators/<login>/permission`: `admin`
      or `write` (maintain reads as write) is actionable; anything else, or an
      unreadable answer, is not. Actionable comments go whole to
      `comments/round-<k>.md` (fenced, the author, where it points, the link),
      the rest by author and link only to `comments/others-<k>.md`; the round
      is saved in `phase6.comments`. Actionable ones start a `comments`
      correction (round id `comments-<k>`) whose brief carries `comments`,
      bringing `templates/instructions/coder/comments.md`: the coder makes a
      change, replies, or says why it doesn't apply; a condition or check
      change is a contract change with a reason naming the comment. Replies:
      **the script posts them, not the coder**. The coder keeps Bash, and
      with it `gh`, so only its instructions keep it from posting or
      re-running CI while it reads other people's text: an accepted risk. It
      writes `comments/replies-coder-<n>.md` (`## <comment
      id>` then the reply), and once that correction is closed and its change
      pushed (`ship_step` runs only then), `next` posts each reply in process,
      cleaned of secret-looking lines and ending with the MARKER: a line
      comment's in its thread (`POST …/pulls/<pr>/comments/<id>/replies`),
      any other as a PR comment that links it; a reply to an id the coder
      wasn't given is never posted; each outcome is kept and the main gate
      names any not posted, never retried. A correction that only replies
      returns `UNCHANGED` and needs no new verification, and gives its round
      back (the comments stay handled, so they are not read again); a reply
      of `no reply needed` posts nothing. An APPROVED review's text never
      reaches the coder: the main gate lists who approved. A correction that
      changed the contract (PLAN.md or MANIFEST.md, compared by a stamp of the
      contract diff taken as it starts) and no code gets an after-commit
      review pass, as new evidence does, so the reviewer judges it.
      What the user kept at a #20 stop (`spec_kept`) reaches the coder's
      brief when it carries comments, so it never undoes a signed-off
      condition for a comment: it replies that the user signed it off. The main gate lists
      the comments not acted on (count and authors, the others file). The
      triager, its parts, `triage/`, `triage_file`/`checks_file`/`earlier`,
      the `TRIAGED` result, the spec-problem route from a comment (#20 is the
      reviewer's alone) and tree_guard's guard on it are gone.
15. **E17: the planner reviews its own plan.** In write mode, once the
    planner has written PLAN.md, it reads a self-review checklist from
    `skills/auto-dev/templates/plan-self-review.md` (its write-mode
    instructions name the file and say to read it only then, never before, so
    the checklist stays out of its context until the draft exists), reviews
    its own draft and revises PLAN.md for what it finds, all in the same job:
    no second spawn and no `CONTINUE` follow-up. The checklist starts with
    "re-read the task as if you hadn't written this plan", then carries the
    plan critic's six checks (the ask whole and no more; conditions a test can
    decide; grounded in the code; covered both ways, checked where it is seen
    and only what the condition states; risk, raised to high when warranted and
    never lowered; size and order), rewritten as things the planner checks and
    fixes in its own plan. It fixes each problem once, in PLAN.md (the planner
    gets the `Edit` tool for it; PLAN.md stays the only file it may change): no
    review file, no blocker list, no counts in its result. A revision that
    writes a kept OVERSIZED plan's steps runs the same review, and an
    OVERSIZED plan that stops at its size check skips the step checks. The `plan-critic` worker
    goes, with `PLAN_REVIEW.md`, `plan-review/`, the round its revision spent,
    the open blockers that forced the post-plan gate on, and the `B` code. The
    post-plan gate on a high-risk plan (or `gates.post_plan`) stays, as does
    the planner's revise mode for the user's direction and an ambiguous
    condition, and its blocked mode.
16. **E18: one review, built like Anthropic's.** Anthropic's own review
    ([Bringing Code Review to Claude Code](https://claude.com/blog/code-review),
    [How the Claude Code team does code review](https://claude.dev/blog/solving-code-review-at-anthropic/))
    finds bugs with several agents in parallel, verifies each finding to drop
    false positives, ranks them, matches depth to risk, and caps rounds. The
    `/code-review` skill a reviewer runs already finds, verifies and ranks with
    its own agents, so auto-dev's high-risk panel (three reviewers each running
    it, re-votes between them, a judge over them, a security reviewer and the
    judge again) repeats that structure three times over.
    - **One `reviewer` at every risk level**, a fresh context separate from the
      coder: it runs `/code-review` and `/security-review`, keeps only the
      findings their verification kept, and judges its own (as the
      standard-risk reviewer does today, with `review-build --solo`). It also
      judges the coder's evidence and contract changes (items 3 and 12).
    - **Depth matched to risk** by the skills' effort level, not by more
      workers: the reviewer is spawned at the plan's review effort on standard
      risk and at least `xhigh` on high risk; on a high-risk change that
      touches sensitive paths, its brief carries the sensitive-path weighting
      (an instructions part, `templates/instructions/reviewer/sensitive.md`).
    - **Findings on code the PR didn't change** are tagged pre-existing and
      never block; the ready-for-review gate lists them.
    - **Rounds:** after the first pass, re-review only the new diff (the
      `after-commit` scope, which skips both skills). After three review passes
      in a row that each found must-fix issues, the next correction goes to the
      planner's revise mode first, with the open findings and the direction to
      reconsider the approach, and then to the coder against the revised plan,
      in the same round; the count starts again after it. The iteration budget
      stays the hard cap.
    - **The reviewer writes its files before running anything else at the end:**
      on 5.3.0 a reviewer ended its turn on `/security-review`'s report without
      writing `CODE_REVIEW.md` five times running. Its instructions put the
      result first, and item 6 asks it again by message before a re-spawn.
    - The `code-reviewer`, `review-judge` and `security-reviewer` workers go,
      with the panel's slots and lenses, re-votes, `votes`, the judge's
      bookkeeping (`findings.md`, the panel's `JUDGMENT.md`, `review-build`
      without `--solo`, and then the flag itself, since one mode is left) and
      `metrics.json`'s `panel` block.

Order: 1 first (it unblocks the benchmark's gate), then the rest in any order;
7 and 8 are the safest, and 3, 12 and 16 go together (the one reviewer must
judge the coder's evidence and contract changes before the coder may make
them). The spawn budget `LeanTest` pins (4 spawns to the first push, 6 to ready
on a happy path) must hold: none of these adds a spawn to the happy path, and
items 12 and 15 remove the verifier and the plan critic from it, leaving the
planner, the acceptance tester and the coder to the first push and the
reviewer to ready (3 and 4); each PR that removes one lowers the pinned counts
and says so (item 15 alone: 3 and 5). Seven of the 13 workers remain: profiler, planner, acceptance tester, coder,
reviewer, lookup and fixer (the planner's self-review is part of its write
job, not a spawn); the `verifier`, `plan-critic`,
`triager`, `code-reviewer`, `review-judge` and `security-reviewer` go.

These documents are planning notes: like the earlier 6.0.0 planning documents,
they are removed before the release PR into `main`.

This plan supersedes most of the single-loop audit's worklist (#163): item 16
does its items 2 and 3 (the panel, judge and security reviewer into one
reviewer) by decision rather than by experiment, and items 12–15 remove the
verifier, the triager and the plan critic, which the audit kept as separate
workers. Its item 4 (the lookup's saved-profile question into a script) is
unaffected.

## How it will be measured

The 5.3.0 vs 6.0.0 benchmark on the fixture repo (tasks t1, d1 and t3, one run
each per version, one at a time, the orchestrator on Sonnet at medium effort)
runs its 6.0 arm after these PRs are merged. Both arms list `.auto-dev/` in the eval
base branch's `.prettierignore`, because 5.3.0 can't get B4. Quality must hold
(hidden tests, PR opened, CI green); the comparison is runs that reach the PR,
stops, refusals, wall time, cost and tokens.
