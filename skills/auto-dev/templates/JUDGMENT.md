<!-- auto-dev template: JUDGMENT.md (strict) — review/pass-<n>/JUDGMENT.md, the reviewer's calls on its own code findings. `autodev.py review-build` builds CODE_REVIEW.md and the pass's corrections.md from it. One `## J<k>` block per finding, numbered from J1, merging duplicates (the same root cause at the same place is one finding). Each line stays on one line. `Coverage:` is `full` when you reviewed the whole scope, else `partial — <why: what you could not cover, or the skill that did not finish>`; a partial one makes the report's confidence Low. `Holds:` is `yes`, `no — <why the path fails or the code already handles it>`, or `pre-existing — <why: the code is in lines this change neither adds nor modifies, and the change doesn't cause it>`; a pre-existing finding is listed for the user and never blocks. The six lines from `Trigger path:` on are required when it holds and its Category is correctness, tests, evidence or acceptance-check, and may be left out otherwise. `review-build` copies `Required change:`, `Where:`, `Trigger path:` and `Test:` into the coder's corrections.md as the finding's entry: keep them as small as `templates/corrections.md` says in its first comment line. With no findings, write no `## J<k>` block. `## Earlier must-fix` names every must-fix finding CODE_REVIEW.md lists as open, or `none`. Filled-in values are an example in TypeScript. Copy everything below this comment, filling in every <...>. -->
# Judgment — pass <n>

Coverage: <full | partial — <why>>

## J1
- Finding: <title>
- Location: `src/todos/list.ts:42`
- Category: <correctness | tests | evidence | acceptance-check | scope | performance | design | conventions | style>
- Holds: <yes | no — <why> | pre-existing — <why>>
- Trigger path: <entry point `file:line` → … → failure, as you confirmed it>
- Judge: <why it holds>
- Where: `<path:line>` — <the code, or the acceptance check, that has to change>
- Test: <the test to add or restore, and what it asserts; for a tests finding, the kind of case and a few examples>
- Required change: <what must change and where: for the coder, or for the acceptance tester when the category is acceptance-check>
- In plain words: <one sentence for the PR's reader>

## Earlier must-fix
- <C2>: <fixed | open>
