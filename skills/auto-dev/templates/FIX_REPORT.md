<!-- auto-dev template: the fixer's report — override/fixer-<n>.md. `record` reads its Changed section (FIXED: every path you changed, in backticks), its Beyond the instruction section (FIXED: one line per path you changed that the instruction did not ask for, or `none`), its Proposal section (NEEDS_CONSENT) or its Why not section (CANNOT_FIX); write `none` in the sections that don't apply. Copy everything below this comment, filling in every <...>. -->
# Fix report

## Instruction
<the user's instruction, word for word, as your brief gives it>

## Changed
- `<path, relative to the worktree; the run's own files as .auto-dev/<path>>` — <what you changed, and which part of the instruction asked for it, or "beyond the instruction">

## Beyond the instruction
- `<path, relative to the worktree: a tooling file or another module the fix needed and the instruction did not name>` — <what you changed, and why the fix needs it; write `none` instead of these lines when every change was one the instruction asked for>

## Proposal
<NEEDS_CONSENT only: the change to PLAN.md, an acceptance check, a dependency or CI the fix needs that the instruction does not cover, which files it would change and why, in a few lines the user can approve as they are; `none` otherwise>

## Why not
<CANNOT_FIX only: why the instruction can't be carried out as given, and what instruction would work; `none` otherwise>
