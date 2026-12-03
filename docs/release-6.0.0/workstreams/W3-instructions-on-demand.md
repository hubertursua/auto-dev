# W3: Instructions on demand

**Branch** `refactor/worker-instructions-on-demand` · **PR title** `refactor: give a worker only the instructions its mode needs`
· **Into** `feat/release-6-0-0` · **Depends on** W1

## Why

An agent file's body is the worker's system prompt and is sent on every
spawn. `agents/verifier.md` is 695 lines, about 600 of them one task section
that covers the checks, the probes, the runs on the old code, mutation and
the running-app pass. A run with no run recipe still reads the running-app
instructions; a re-check pass still reads what only a first pass does.
`agents/acceptance-tester.md` is 401 lines with three modes (`write`,
`repair`, `fault`), and each spawn uses one. The article calls this context
bloat and removes it with progressive disclosure. This repo already does it
once: the held-back experiment's instructions live in
`skills/auto-dev/templates/held-back/` and reach a brief through a slot that
reads `none` on every other run.

## What to build

**1. Change the rule.** `CLAUDE.md` (*Changing the skill's Markdown*) says a
worker's instructions are its agent file, with the held-back experiment as
the one exception. Rewrite that rule: the agent file holds what every spawn
of the worker needs (its limits, how it is briefed, the result block);
instructions for one mode, or for a step that a run's settings turn off, may
live in `skills/auto-dev/templates/instructions/<worker>/<part>.md` and reach
the worker through its brief. Keep the reason the old rule gave: the
orchestrator never reads them, and `brief` puts them in place.

**2. Choose how a part reaches the worker.** Prefer the way the held-back
slot works today (read `lib/cmd_work.py` and `lib/held_back.py` first): the
brief carries the part, so the worker has it after the one file it already
reads first. Don't make the worker choose what to load: which mode and which
settings apply is a fact the script knows, and a worker that skips a file
would skip rules.

**3. Split the acceptance tester first.** It is the smaller and cleaner case:
move `## Mode: write`, `## Mode: repair` and `## Mode: fault` out, leave the
shared sections, and have the brief carry the one mode's part.

**4. Then the verifier.** Split by what a spawn can skip:

- the running-app pass, when the profile has no run recipe (the brief's
  `run_recipe` slot already says so);
- the runs on the old code, when `old_code_runs` is off;
- mutation, when the cap is 0;
- what only a first pass does, on a re-check (the `mode` and `what_changed`
  slots).

Find the seams by reading the file; if a step's rules are woven through the
others, leave that step in the agent file and say so in the PR. Smaller and
correct beats smaller.

**5. Move text, don't rewrite it.** This PR changes where a sentence lives,
not what it says. A rewording, even a better one, is a separate PR, because
it would make a behavior change impossible to tell from a move.

**6. Check it in `tools/check-repo.py`.** Every part file is named by the
script table that loads it and every part the table names exists; each
`{{slot}}` in a part is a slot `brief` knows for that worker; the rules that
apply to agent files (no `cd … && git`, no `$(…)`, no shell variable, no
stack's terms) apply to part files too.

## Tests

- `tests/test_work.py`: for each worker and mode, the brief carries exactly
  the parts that mode and those settings need, and a part that doesn't apply
  is absent.
- **The equivalence test.** For each mode with everything on, the agent file
  plus the brief's parts must contain every line the 5.3 agent file had for
  that mode, in order. Build it from `git show 5ced9ba:agents/<worker>.md`
  saved as a test fixture. This is the guard against a rule lost in the move.
- `tests/test_check_repo.py`: each new rule fails on a planted fault.
- `LeanTest` in `tests/test_next.py` passes unchanged: no spawn is added.

## Measure

With W1 merged: report the size of each worker's system prompt and brief
before and after, per mode. If a fixture repo is available (`02-plan.md`,
D1), run the measured set twice and apply the keep rule. A rule that only
shows up missing in a live run is exactly what this change risks.

## Docs

- `CLAUDE.md`: the rewritten rule, the new folder, the `check-repo.py`
  sentence.
- `README.md`: *Repository layout* (the new templates folder); *How the
  build is verified* only if it says where the verifier's instructions live.
- No `Upgrade note:` unless the measured set shows a user-visible change.

## Done when

The equivalence test passes for every mode, the three checks and the
identity check pass, the PR reports the before and after sizes, and no rule
is stated in two places.
