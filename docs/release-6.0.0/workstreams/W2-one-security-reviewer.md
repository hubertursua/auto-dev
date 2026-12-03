# W2: One security reviewer

**Branch** `refactor/one-security-reviewer` · **PR title** `refactor: merge the two security reviewer agents into one`
· **Into** `feat/release-6-0-0` · **Depends on** nothing (start after W1 merges, to avoid conflicts)

## Why

`agents/security-reviewer.md` and `agents/security-reviewer-sensitive.md`
are the same 142 lines except for the name, the description, one sentence
("Weight the sensitive paths `PLAN.md` names hardest.") and the result
block's `worker:` line. Two copies of one prompt drift. The difference is one
instruction, which is what a slot is for.

## What to build

- Delete `agents/security-reviewer-sensitive.md`.
- In `agents/security-reviewer.md`, carry the sentence through a slot that
  `brief` fills when `PLAN.md` has security criteria and that reads `none`
  otherwise. `security_criteria` in `lib/cmd_checks.py` already decides this;
  today it picks the agent type, and after this change it fills the slot.
  Register the slot in `lib/briefs.py` (AUTO for this worker).
- Remove the second name everywhere it is routed or listed:
  `SECURITY` and the kept-slots table in `lib/cmd_next.py`, `RESULTS` in
  `lib/briefs.py`, the worker tuple in `lib/cmd_work.py`, the printed agent
  type and docstring in `lib/cmd_checks.py`,
  `skills/auto-dev/templates/SECURITY_REVIEW.md`, the worker table in
  `skills/auto-dev/SKILL.md`, and `README.md`.
  Find the rest with `grep -rn "security-reviewer-sensitive" . --exclude-dir=.git --exclude-dir=.claude`.
  Leave `UPGRADING.md`'s older sections as they are: they describe past
  releases.
- If `autodev.py checks`' output line changes, update its docstring and every
  reference file that quotes it (`CLAUDE.md`, *Keep the CLI contract*).

## Tests

- `tests/test_next.py`: a high-risk run with security criteria spawns
  `auto-dev:security-reviewer` with the slot set; one without them gets
  `none`. Update every test that names the removed agent.
- `tests/test_work.py`, `tests/test_parsers.py`: the same rename.
- `tests/test_check_repo.py` needs no new rule: the existing checks (every
  worker in `RESULTS` has an agent file, the model tables agree) already fail
  if a reference is left behind. Show that in the PR by running
  `tools/check-repo.py` once before the last reference is removed.

## Evals

Update each expectation in `skills/auto-dev/evals/evals.json` that names the
sensitive reviewer. Its meaning stays: the review weights the sensitive paths.

## Docs

- `README.md`: *Models and effort* table, *Size check* (its last sentence
  about the sensitive-path reviewer), *Review on the draft PR*, *Agent
  hierarchy* if it names the agent.
- `Upgrade note:` the agent type `security-reviewer-sensitive` is gone; one
  security reviewer is told when the plan has security criteria. Anyone who
  linked agents by hand (`README.md`, *Install without the plugin*) should
  remove the stale link.

## Done when

No file outside `UPGRADING.md` and this folder names the removed agent, the
three checks and the identity check pass, and a brief for a plan with
security criteria carries the sentence the deleted file had.
