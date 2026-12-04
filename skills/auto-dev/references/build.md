# Build stage (Phases 4–5)

`autodev.py next` drives the Build stage; the steps it hands you are in section
2. `autodev.py` means `python3 <skill-dir>/scripts/autodev.py`.

## 1. Enter the worktree

Coming from the Plan stage, you are in it already. On a run resumed in the
Build stage, `cd <worktree>` (the tree `resume` printed) and read
`.auto-dev/HANDOFF.md` if there is one, and nothing else in `.auto-dev/`: the only other file it
lists, `profile.md`, is there for a question about the stack, and nothing in
this stage's loop needs it.

## 2. Run the loop

Follow **The loop** in `SKILL.md` until `next` exits 3, 4 or 6. `next` names
each worker to spawn. The coder builds from the plan, runs the quality gate to
green, and then verifies its own work in the same job: it runs the acceptance
checks, its own probes, the mutation check and, with a run recipe, one pass
against the running app, and writes `SPEC_EVAL.md`. A check or a condition
the build shows wrong, or a condition missing, it changes or adds itself,
with its reason (`agents/coder.md`, _Changing the contract_): the run does
not stop for it, and the ready-for-review gate lists each change first. When
the risk re-check raises the tier after the build, `next` spawns the coder once more in verify
mode, to extend its mutation check to the high-risk cap (the code is
unchanged, so its other evidence stands); spawn it as named. The
steps that are yours:

- **The quality gate.** `next` asks **you** to run it as a script, with no
  worker: `autodev.py quality-gate --dir <artifact-dir>`, with the Bash tool's
  timeout at 600000 ms (when the whole gate can take longer, run it in the
  background and wait for it). Whatever it exits, run its `AFTER` line
  (`next`). You never read the lint reports or the code. It runs each
  non-test check whole, and, when CI is watched and the gate has one test
  check, that check only on the change's tests (one it can't scope is left to
  CI): CI is the one full run of the test suite. When the gate has two or more
  test checks, or CI isn't watched, it runs every check whole, and when a CI
  watch after the push can't see CI, `next` asks for it again, every check
  whole, before the PR goes on.
- **Into the Ship stage.** Once the gate is green, `next` says the run goes on
  to the Ship stage in this session: read `references/ship.md`, as its
  `ACTION` says, then run `next`. Don't stop or hand off.

## Stops in the Build stage

Every stop is exit 4 with its reason in `REPORT`
(`references/tables.md`, _Stop conditions_), and most ask how to go on
(`SKILL.md`, _A stop_). The usual ones here:

- the quality gate is still red after the coder's corrections (#9; up to two,
  the second only when the first changed what fails): the user
  fixes it (the fixer, or themselves), retries (_I fixed it myself_ runs the
  gate again), or signs the failing checks off, which counts them green for
  the rest of the run. A gate `next` asked for 3 times on the same code with no
  run recorded is #9 too, with no sign-off offered;
- the coder stopped a step and the planner found the conditions can't be met
  as written (#8), or the coder stopped a step again after the planner's
  third decision in a row (#22; each decision before it is free);
- the mutation step of the coder's verification may have left a planted
  change in the source (#10): tell the user not to build on the tree until
  they've checked the paths the coder named.
