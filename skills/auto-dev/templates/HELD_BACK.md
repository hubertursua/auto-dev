<!-- auto-dev template: HELD_BACK.md (strict) — held-back/HELD_BACK.md, written only on a run whose brief says held-back checks are on (an experiment). Filled-in rows are an example in TypeScript. Replace them. Copy everything below this comment, filling in every <...>. -->
# Held-back checks — <task>

An experiment (`held_back_checks: true`). One extra scenario for each condition
that has a fail-to-pass check, run on the untouched tree at <short sha>. They
are in no test file of the repo and in no commit: the coder is never shown
them, and the verifier runs them first. Each one's run on that tree is in
`base-run/<id>.txt`, beside this file.

| # | Check (path :: test name) | Level | Base run |
|---|---------------------------|-------|----------|
| P1 | `.auto-dev/held-back/checks/todos-delete.test.ts` :: "deleting the second of two todos leaves the first in the list" | integration | failed: `TypeError: todos.delete is not a function` |
| PS1 | <path under held-back/checks/ :: name> | <unit, integration or end-to-end> | failed: expected 404, got 200 |

One row per condition, never two. Every check here is fail-to-pass: its Base
run is a right-reason failure, or `not re-run (repair)` after a repair. Its
path is under this folder's `checks/`, written from the worktree root, and its
test name is no committed check's.

## Not written
| # | Why no held-back check was written |
|---|------------------------------------|
| <id> | <its only checks are pass-to-pass \| it is not automatable \| the runner cannot run a file from this folder: <what it printed> \| no second scenario fails for the right reason: <why>> |

<"None." when every condition with a fail-to-pass check has a held-back check>
