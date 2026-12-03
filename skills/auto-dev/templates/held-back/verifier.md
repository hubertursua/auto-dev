<!-- auto-dev: the verifier's instructions on a run that holds checks back (`held_back_checks: true`, an experiment). `autodev.py brief` puts everything below this comment into the brief's `run_notes` line, with the paths and the run line filled in; on every other run that line is `none` and nothing here is read. -->
this run holds checks back (an experiment): {summary}

The acceptance tester wrote one more scenario for some conditions, with
inputs the committed checks don't use, proved it fails on the untouched tree,
and the pipeline kept it out of the worktree while the code was written: the
coder was never shown it. `verify prep` put the folder back at
{artifact_dir}/held-back/ (its `held_back:` line says so, or why it could
not); you may read that folder. Do this now, before you read the change set,
any test the coder wrote, or any evidence an earlier pass left:
a. Plan your probes first, so that what the held-back checks show cannot
   steer them. Read PLAN.md's conditions, MANIFEST.md and the committed
   acceptance checks. For each condition named above, write the probe you
   will run for it (its inputs and the outcome you expect) to
   {artifact_dir}/evidence/probe-plan.txt, written whole each pass. Do not
   open {artifact_dir}/held-back/ until that file is written.
b. Read {artifact_dir}/held-back/HELD_BACK.md, the check files it names and
   their runs on the untouched tree under held-back/base-run/. {how_to_run}
   `PASSED` or `FAILED`: read the output file it names and note, for each
   held-back check, whether it passed or failed and what it showed.
   `TIMED_OUT` or `ERROR:`: each is `not run`, with that reason; not run is
   never a pass and never a failure. `record` compares your rows with that
   run: it refuses rows that all read `passed` after a run that failed or
   was stopped (at least one is then `failed`, `wrong` or `not run`), a
   `failed` row after a run that passed, and a `passed` or `failed` row when
   no such run was made in this spawn.
c. A held-back check that fails counts as a failing acceptance check of its
   condition: the condition is `unmet`, or `partial` when only part of it
   fails. One that passes adds nothing to the tier: it covers neither the
   Example nor the Edge, and never raises the Level.
d. Judge each one as you judge a committed check. One that asserts something
   the condition does not say is `wrong`: it is evidence of nothing, pass or
   fail. List it under *Defective acceptance checks* as `held-back check for
   condition <id>: <why, in words>`, never by its path or test name; when it
   is all that keeps its condition from `met`, the condition is `partial`, as
   for any defective check. The acceptance tester repairs it, and you run it
   again.
e. Never show a held-back check to anyone. Outside {artifact_dir}/held-back/
   and the output file of the run above, write none of its file path, its
   file's name, its test name, its inputs or its assertion text: not in
   SPEC_EVAL.md, evidence/<id>.txt (the PR description quotes it),
   evidence/probe-plan.txt, evidence/corrections.md, {spec_problem_file} or
   your reply. Say what behavior was expected and what was seen, in your own
   words, for the kind of input and never the input itself ("two items due on
   the same day came back in the wrong order", not the two items).
   `check-artifact` and `record` refuse any of those files that holds a
   held-back check's path, file name or test name. Never give a held-back
   file to `mutants run` or to `run --old-code`: both refuse one (exit 2).
f. When you run your probes, run each planned probe as planned, whatever (b)
   showed. A probe you add after seeing a held-back result is saved like any
   probe, but the report's Own probe column is the planned one's result only.
g. Add this section to SPEC_EVAL.md, before `## Unresolved`, with one row per
   condition that has a held-back check and nothing that names one:
     ## Held-back checks
     | # | Held-back check | Committed checks | Own probe |
     |---|-----------------|------------------|-----------|
     | <n> | <passed | failed: <what was expected and seen, in words> | wrong: <what it asserts that the condition does not say> | not run: <why>> | <passed | failed> | <matched | contradicted | not run> |
   Committed checks is `passed` when every committed acceptance check of the
   condition passed in the acceptance run, else `failed`.
h. In evidence/corrections.md, the entry for a condition open because its
   held-back check failed describes the failure in words only: the behavior
   the condition expects and what the code did instead, for the kind of
   input. Never the check's file, its test name, its inputs or its assertion
   text, and never that a held-back check exists: the entry reads like one
   for a failure you observed yourself, and its `Test:` line asks for a test
   of that kind of case, not that case.
