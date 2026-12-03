# W4: Continue a worker for its own follow-up job

**Branch** `feat/continue-a-worker` · **PR title** `feat: send a worker's follow-up job to the same worker`
· **Into** `feat/release-6-0-0` · **Depends on** W1, W3

## Why

The article's first argument is that an agent which saw every earlier step
does better than one handed a summary. auto-dev pays that cost between a
worker and its own later self:

- the plan critic asks for a revision, and a fresh planner re-reads the
  ticket and the code to revise the plan it never saw being written;
- the verifier or the reviewer leaves something open, and a fresh coder
  re-learns the change before correcting it;
- `record` refuses a result, or a worker stops at its turn cap, and a fresh
  worker is briefed with `previous_issues` and told to start from the files
  the last one wrote.

Claude Code documents that sending a message to a finished subagent resumes
it with its full conversation history, and that the resumed run can read the
prompt cache the first run warmed.

## Which follow-ups are continued, and which never are

| Follow-up | Continue? |
| --------- | --------- |
| a result `record` refused, any worker | yes |
| a worker that stopped at its turn cap | yes |
| the planner's revision after the critic's review | yes |
| the plan critic's re-check of that revision | yes: it re-checks its own blockers |
| the coder's correction after the verifier, the review or red CI | yes |
| the verifier's second and later passes | **no** |
| any reviewer, panelist, judge or security reviewer on a later pass | **no** |
| the acceptance tester's repair or fault mode after its write mode | **no**: it rules on its own check, and a fresh look is the point |
| any worker in a new session | no: the earlier worker is gone |

The rule behind the table: continue a worker when its next job builds on its
own last one. Never continue a worker whose next job is to judge a build
again, because a judge that remembers passing something is inclined to pass
it again.

## Spike first

Answer these by trying them in Claude Code, and put the answers in the PR.
The documentation is silent or partial on each.

1. Does a continued worker of a **plugin's** agent type keep its tools, model
   and effort?
2. The docs say a message to a finished subagent resumes it **in the
   background**. Confirm it, and confirm the orchestrator is notified when it
   ends, as for the parallel spawns it already waits on.
3. Does the turn cap (`maxTurns`) start again on a continuation? If it
   carries over, a coder near its cap of 150 must not be continued.
4. Is the message tool always available to the orchestrator, or loaded on
   demand, and does the skill need to say how to load it?
5. What does the orchestrator see when the worker can no longer be reached?

If the spike shows continuation can't be made reliable, stop and report: W4
is then dropped from 6.0.0 and the release goes on without it.

## What to build

- **`next` says when a job may be continued.** Beside `AGENT` and `PROMPT`,
  a `CONTINUE` line naming the earlier spawn (`<worker>-<n>`) whose worker
  should get the prompt. `next` prints it only for the follow-ups in the
  table, only when that spawn ended in this session (it knows: a checkpoint
  or a `resume` since then means a new session), and only when the run's
  settings allow it.
- **The orchestrator's rule, in `SKILL.md`,** stated once in *The loop*: for
  a `CONTINUE` line, send the `PROMPT` to the worker you spawned for that
  job, if you still have it and can message it; otherwise spawn the `AGENT`
  as usual. Then wait for it as for any worker and run `next`. The
  orchestrator needs no new judgment: it either has that worker or it
  doesn't.
- **The brief says which it is.** A continued worker gets a short brief:
  what changed since its last job and what to do now, not the whole job
  again. A fresh spawn of the same job gets the full brief, as today. Both
  come from `autodev.py brief`; never have the orchestrator write one.
- **The fallback is always a fresh spawn.** If the orchestrator can't reach
  the worker, the same `next` step must work with a fresh agent: the full
  brief is written alongside the short one, or `next --reissue` gives it.
  Never a stop.
- **The off switch.** A `.auto-dev.yml` key `continue_workers` (and the same
  key in a saved profile if the others of its kind are there), validated by
  `validate-config.py`. It is on by default (`02-plan.md`, D3).
- **Counted as a spawn.** A continuation is a brief like any other in
  `state.json` and counts toward the spawn budget and the iteration budget.
  Mark it, so `metrics.json` (W1) can show fresh and continued spawns apart.

## Files

`skills/auto-dev/scripts/lib/cmd_next.py` (the `CONTINUE` line, where
`pending_briefs` and the correction and revision steps brief a worker),
`lib/cmd_work.py` and `lib/briefs.py` (the short brief, the mark),
`lib/metrics.py`, `validate-config.py`, `skills/auto-dev/SKILL.md`, the
agent files of the planner, the plan critic and the coder (how a continued
job is briefed), `skills/auto-dev/references/tables.md` and `profiles.md`
(the key), `README.md`, evals, tests.

## Tests

- `tests/test_next.py`: `CONTINUE` is printed for each "yes" row and for no
  "no" row; not after a checkpoint or a `resume`; not with the key off.
  `LeanTest` keeps its numbers: 4 and 6, and 6 and 8 with one plan revision.
- `tests/test_work.py`: the short brief and the full brief for the same job;
  the fallback path records a result the same way.
- `tests/test_scripts.py`: `validate-config.py` accepts and rejects the key.
- The resume-build fixtures: regenerate with `AUTODEV_WRITE_FIXTURES=1
  python3 -m unittest tests.test_eval_fixtures` if the state changes, never
  by hand.

## Evals

Add expectations to `skills/auto-dev/evals/evals.json`: on a plan revision
and on a coder correction in one session, the follow-up goes to the same
worker; after `auto-dev continue` in a new session, it is a fresh spawn.

## Measure

Run the measured set twice and compare with the baseline (`02-plan.md`). If
an expectation that passed in both baseline runs now fails, stop and tell the
maintainer: the default is theirs to change. The eval
with a correction is the one that should move. Report tokens and seconds for
the planner, the plan critic and the coder, fresh against continued.

## Docs

- `README.md`: *Agent hierarchy* (its opening says the orchestrator "spawns a
  fresh worker for each job"), *One session, with checkpoints*, *Size check*
  (a continuation counts as a spawn), *Stack profiles* (the key), *Safety* if
  the turn-cap behavior changed.
- `Upgrade note:` what is continued, the key that turns it off, and its
  default.

## Done when

The spike's answers are in the PR, every continuation has a tested
fresh-spawn fallback, no judge is ever continued, `LeanTest` is unchanged,
the three checks and the identity check pass, and the PR shows the measured
comparison.
