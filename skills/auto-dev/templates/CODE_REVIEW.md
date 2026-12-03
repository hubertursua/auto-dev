<!-- auto-dev template: CODE_REVIEW.md (strict) — written by `autodev.py review-build` from the reviewer's JUDGMENT.md, never by hand. Copy everything below this comment, filling in every <...>. -->
# Code review — <branch>

**Overall confidence: <Medium | Low>** — reviewers finished: 1/1; coverage: <full | partial — <why> (pass <n>)>
Latest pass: <n> — scope: <scope>
Tree: <hash from check-fresh.py --print-tree for this pass>
Must-fix: <open> open · <fixed> fixed   ·   Advisory: <n>   ·   Noise: <n>   ·   Pre-existing: <n>

## Must-fix
| ID | Finding | Location | Category | Confidence | Status |
|----|---------|----------|----------|------------|--------|
| C1 | <title> | `path:line` | correctness | Medium | open |
| C2 | <title> | `path:line` | tests | Medium | fixed (pass 2) |

### C1 — <title>
Trigger path: <entry point `file:line` → … → failure, as the reviewer confirmed it>
Judge: <why it holds>
Where: `<path:line>` — <the code, or the acceptance check, that has to change>
Test: <the test to add or restore, and what it asserts; for a tests finding, the kind of case and a few examples>
Required change: <what must change and where: for the coder, or for the acceptance tester when the category is acceptance-check>
In plain words: <one sentence for the PR's reader>

## Advisory
| ID | Finding | Location | Category | Confidence | Why advisory |
|----|---------|----------|----------|------------|--------------|

## Noise
| ID | Finding | Why dismissed |
|----|---------|---------------|

## Pre-existing
| Finding | Location | Category | Why pre-existing |
|---------|----------|----------|------------------|

## Passes
| Pass | Scope | Must-fix found | Pre-existing found |
|------|-------|----------------|--------------------|
| 1 | whole change | 2 | 0 |
