---
name: auto-dev
description: >-
  Carries one coding task from a ticket, idea or spec to a reviewed pull
  request: understand it, agree the plan with the user, build it with tests,
  open the PR and get CI green. Use when the user wants a whole feature or fix
  taken all the way to a PR ("auto-dev this", "take it all the way to a PR",
  "pick up JIRA-1234 and ship it"). Not for one slice of the work, such as
  fixing one test or explaining code.
---

# auto-dev

Take the task you were given to a pull request a teammate would be glad to
review: it does what the task asks, nothing more, is tested, and is green in
CI. The user stays in charge of two decisions, the plan and the merge, and you
handle everything between them.

## 1. Understand the task

Read the task, then the code it touches: the modules involved, their callers,
the tests around them, and the repo's own guidance (CLAUDE.md, CONTRIBUTING,
the README). Look for every caller of what you will change, not only the one
the task names: a change that breaks a second caller is the most common way a
correct-looking PR goes wrong.

Find out how the repo checks its work: the CI configuration, and the lint,
type-check, format and test commands it runs. Those commands are the repo's
definition of done, so you will run the same ones before you push.

## 2. Agree the plan

Write a short plan and ask the user to approve it before you change any code.
They decide what gets built; catching a misunderstanding here costs a minute,
catching it in review costs the whole build. The plan says:

- **What will be true when you're done:** each behavior the task asks for, as
  something a person could observe, with one concrete example and the edge
  case most likely to be got wrong.
- **Scope:** what you will change, and anything nearby you will deliberately
  leave alone.
- **Approach:** where the change goes, in a few lines.

Then stop and wait for the answer. If the user asks for changes, revise and ask
again.

## 3. Build it

Work on a new branch (the user or the environment may name it). Build the
change the way the codebase already does things: match its structure, naming,
error handling and comment style.

Test each behavior in the plan with a test that would fail if the behavior
broke, including its edge case. Keep existing tests honest: change, skip or
delete one only when the task changes the behavior it checks, and say why in
the PR.

**Stay in scope.** If you find a bug or a cleanup outside the task, don't fix
it in this PR: list it under *Follow-ups* in the PR description. A PR that does
one thing can be reviewed quickly and reverted cleanly. The exception is a
problem that blocks the task; then fix it and say so.

Before you push, run the repo's checks (step 1) and fix what they report. A
check that also fails on the untouched base branch isn't yours to fix: leave it
and say so in the PR.

## 4. Open the PR and get CI green

Commit, push your branch, and open the pull request as a **draft**, against the
base branch you were given (the repo's default branch if none). The description
says:

- what changed and why, in a few sentences;
- for each behavior in the plan, the test that shows it;
- any existing test you changed, skipped or removed, and why;
- *Follow-ups*: anything you noticed and left out of scope.

Watch CI on the PR until it finishes. If it fails, read the failing job's logs,
fix what your change caused, and push again. A failure your change didn't cause
(a flaky test, the runner, a missing secret) is the user's call: describe it
and stop.

## 5. Hand it over

When CI is green, tell the user the PR is ready and ask whether to mark it
ready for review. Mark it ready when they say yes.

Never merge the PR: the user merges. Never force-push, and push only your own
branch, because others build on the history of every other branch.

## Working well

- You can use subagents when they help: to explore a large area in parallel,
  or to keep a long log out of your context. You don't have to.
- If the task is too big for one reviewable PR, say so at the plan step and
  propose how to split it.
- If something in the environment gets in your way (a command refused, a
  credential missing, a tool failing without an error), say what happened in
  your hand-over, so it can be fixed.
