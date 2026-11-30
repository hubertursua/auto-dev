<!-- auto-dev template: SPEC_EVAL.md (strict). Filled-in rows are an example in TypeScript. Replace them. Copy everything below this comment, filling in every <...>. -->
# Acceptance evaluation — <task>

Read from the working tree, against the commit the worktree was cut from (`<CUT sha>`).
Tree: <hash from check-fresh.py --print-tree after your last run>
Pass: <first | re-check after <what changed>> · acceptance run: <n passed / n total> (`evidence/acceptance.txt`)

| # | Condition | Verdict | Tier | Level | Evidence | In plain words |
|---|-----------|---------|------|-------|----------|----------------|
| 1 | <condition, in the plan's own words> | met | Strong | integration | acceptance `todos.test.ts` :: "owner deleting…" passed (`evidence/C1.txt`) | the test written before the code passes |
| 2 | <condition> | met | Adequate | integration — not verified against the running system: the profile has no run recipe | expected `GET /todos` without the deleted id; saw it (`evidence/C2.txt`) | checked by listing the todos after a delete |
| 3 | <condition> | partial | Weak | none — not verified against the running system: <why nothing was run> | <what holds, what was not run, and why> | <the same, for a reader who doesn't know this pipeline> |
| 4 | <condition> | unmet | Strong | unit | acceptance check failed: <the failing assertion, one line> | <what still fails, in a sentence> |
| 5 | <condition> | manual | — | — | a human must check: <exactly what, and how> | <what a person should check> |
| S1 | <security/compliance criterion> | met | Strong | integration | <check passed> | <one sentence> |

Verdicts: `met` needs every acceptance check for the condition passing AND Strong
or Adequate evidence AND no surviving mutant judged a test gap on its lines; Weak evidence caps a condition at `partial`; a failing
acceptance check is `unmet`; `manual` only for a condition MANIFEST.md lists as not
automatable that could not be observed here either. Security/compliance criteria
are rows in this table — never a separate pass.

Level is the level the condition was actually checked at, whatever its verdict
or tier: `unit`, `integration` or `end-to-end`, the lowest Level MANIFEST.md
gives its acceptance checks (with no check, the level of the run the tier rests
on), or `none` when nothing was run for it; or `running system`, only for a
condition exercised in the started app through `autodev.py app do` (the
script's transcript must show it). It is never left to be inferred:
when it is `none`, or below the condition's Verify by, or the condition
describes behavior a user or caller of the running system sees and the level
is below end-to-end, the cell goes on
` — not verified against the running system: <the reason>`: that the profile
has no run recipe, what kept the app from starting, the way or step the recipe
lacks.
`—` only on a `manual` row.

## Test integrity
`check-tests.py` exit <0 | 1 | 3> (`evidence/integrity.txt`)

| Finding | Location | Judgment | Reason |
|---------|----------|----------|--------|
| REMOVED_ASSERTION | `src/todos/todos.test.ts:-42` | Justified | condition 3 changes the response to 404 |
| ADDED_SKIP | `src/todos/list.test.ts:10` | Unjustified | no condition removes this behavior |

<"None." when the audit is clean and the diff shows no gaming>

## Mutation
<n> mutants (cap <n> | off): <n> killed · <n> timeout (counted caught) · <n> survived · <n> invalid · <n> carried forward (`evidence/mutation-record.json`)

| Mutant | Location | Change | Condition | Judgment |
|--------|----------|--------|-----------|----------|
| M4 | `src/todos/todos.ts:58` | `n <= 10` → `n < 10` | 2 | Test gap — no test accepts exactly 10; condition 2 partial |
| M7 | `src/todos/todos.ts:71` | `items.sort(byDue)` → `items.sort((a, b) => byDue(b, a))` | — | Equivalent — the list has at most one element here |

<this pass's survivors only: a carried-forward mutant was caught, so it is never listed; "None survived." when none did>

## Defective acceptance checks
<each check that asserts something PLAN.md does not say, or is too weak for
what MANIFEST.md says it covers, named as MANIFEST.md names it (`path` ::
"test name"), and why — or "None.">

## Behavior changes no condition asked for
- Ran `npx vitest run src/todos/list.test.ts -t "no todos"`: with no todos, the old code returned an empty list; the new code throws.

<one `- ` line, as above, for each difference a probe showed between the old
code and the new that no condition asks for and none forbids, in plain words
with no condition ID: what was run, what the old code did, what the new code
does. A person confirms each at the ready-for-review gate; none changes a
verdict. "None: <k> probes ran on the old code and behaved the same." when
none differed; "Not checked: <why>" when no probe could run on the old code.>

## Held-back checks
| # | Held-back check | Committed checks | Own probe |
|---|-----------------|------------------|-----------|
| 1 | passed | passed | matched |
| 2 | failed: with two todos due on the same day, expected both listed in the order added; the second came first | passed | contradicted |

<only on a run whose brief's held-back line names checks (an experiment): one
row per condition that has a held-back check, and nothing that names one (no
path, test name, input or assertion text; say what was expected and seen in
words). Held-back check: `passed`, `failed: <in words>`, `wrong: <what it
asserts that the condition does not say>` or `not run: <why>`. Committed
checks: `passed` when every committed acceptance check of the condition
passed, else `failed`. Own probe: `matched`, `contradicted` or `not run`, for
the probe you planned before running the held-back checks. On every other run,
leave this section out, heading included.>

## Unresolved
<every condition still partial or unmet, and every Unjustified finding, as this
pass found them, then every `manual` condition, then every Edge left for a
person (a met condition whose `<n> (Edge)` you could not observe). This is
what the PR body's unticked boxes are drawn from.>
