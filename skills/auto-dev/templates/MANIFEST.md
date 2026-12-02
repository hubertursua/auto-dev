<!-- auto-dev template: MANIFEST.md (strict). Filled-in rows are an example in TypeScript. Replace them. Copy everything below this comment, filling in every <...>. -->
# Acceptance checks — <task>

Written from PLAN.md's conditions alone, run on the untouched tree at <short sha> (`git rev-parse HEAD` before any check was written: the commit the worktree was cut from).
The checks are committed, before any code, as their own commit (`test: acceptance checks for <task>`).
Each condition's run on that tree is in `base-run/<id>.txt` (`base-run/P1.txt`).

| # | Condition | Check (path :: test name) | Covers | Level | Kind | Base run |
|---|-----------|---------------------------|--------|-------|------|----------|
| P1 | <condition, in the plan's own words> | `src/todos/todos.test.ts` :: "owner deleting a todo removes it from the list" | Example | integration | fail-to-pass | failed: `TypeError: todos.delete is not a function` |
| P1 | <same condition> | `src/todos/todos.test.ts` :: "deleting a todo that does not exist returns not found" | Edge | integration | fail-to-pass | failed: `TypeError: todos.delete is not a function` |
| P2 | <condition> | <path :: name> | <Example, Edge, Other: <which part>, or Property: <the invariant>> | <unit, integration or end-to-end> | pass-to-pass | passed |
| PS1 | <security/compliance criterion> | <path :: name> | Example | integration | fail-to-pass | failed: expected 404, got 200 |

A fail-to-pass check whose Base run is not a right-reason failure does not belong
here. A repaired check reads `not re-run (repair)`. A check written after the
build, for a fault the verifier saw in the running application (fault mode),
reads `failed on the built code: <reason>`: it failed on the code as built,
and never ran on the untouched tree. Covers may name more than
one part (`Example, Edge`) when one check covers both. A property-based check
has a row of its own whose Covers is Property: <the invariant>, never beside
another part (`Example, Property: …`): it is extra to the condition's Example
and Edge rows, and covers neither.

## Not automatable
| # | Condition | Why no check can drive it | Proxy a verifier can run |
|---|-----------|---------------------------|--------------------------|
| <id> | <condition> | <reason> | <command, request or log line — or "none"> |
| <id> (Edge) | <the condition's Edge line> | <reason> | <proxy — or "none"> |
| <id> (Running) | <a fault seen in the running application that no test at any level reaches (fault mode only)> | <reason> | <the `autodev.py app do` call that showed it> |

<"None." when every condition, and every Edge, has a check>

## Assumptions
- <each choice made about entry points or expected values, and why>
