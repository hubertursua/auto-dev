# Single loop plan

The single agent loop kit's step 0 (audit), run on auto-dev 6.0.0. The kit is
<https://github.com/anthropics/single-agent-loop-kit>, the companion to
[Building agents: When to fold subagents into your main agent loop](https://claude.com/resources/articles/building-agents-when-to-fold-subagents-into-your-main-agent-loop).
The backing record is `inventory.tsv` beside this file. Like the 6.0.0
planning documents, this folder is planning, not part of the plugin: remove it
before the release PR. If it stays on `main` for the kit's later steps, the
README's *Repository layout* needs a `docs/` line (CLAUDE.md, "the repo's
folders").

Audit date: 2026-12-03
Repo and commit: auto-dev, `feat/release-6-0-0` at 5108997 (6.0.0, unreleased)

## Status

- [x] Verdicts agreed with the person (end of step 0), 2026-12-03, through open questions 1-6
- [ ] Main eval agreed and baseline measured (end of step 1)

A new session picks up at the first unticked box here, then at the first unticked item in
the worklist.

## What the audit had to work with

- **Code.** The 13 agent files in `agents/`, the instruction parts in
  `skills/auto-dev/templates/instructions/`, `SKILL.md`, and
  `skills/auto-dev/scripts/lib/cmd_next.py`, which picks every step.
- **Traces: none from 5.x or 6.0.** The newest subagent transcripts on the
  maintainer's machine are six runs of the speed-up benchmark on auto-dev
  4.21.0 (2026-11-02, three tasks, two reps each). They were turned into the
  kit's trace format (one row per worker spawn: run, start time, worker,
  duration, input tokens, peak context) and run through the kit's
  `scripts/coupling_map.py`. 4.21.0 had workers 6.0.0 no longer has (`define`,
  `define-reviewer`, `plan-reviewer`, `cleanup`) and none of `reviewer`,
  `lookup`, `fixer` or `profiler` ran in them. So per-worker context sizes come
  from those traces where the worker still exists, or from its predecessors
  where it was renamed or folded (the plan critic's from `define-reviewer`
  and `plan-reviewer`). Every 6.0.0 traffic figure is inferred from the code,
  so by the kit's rule no verdict is above `medium` confidence.
- **Fewer than 50 traces.** The script itself says to read every number as a
  hint.
- **The 6.0.0 findings** (`docs/release-6.0.0/01-findings.md`, removed from
  the release branch in 0b178e7) applied the same article by hand. The audit
  reached its verdicts from the code and traces first, then compared.

## Verdicts

The kit's three reasons a subagent earns its own context: (1) it reads far
more than the main agent needs afterwards, (2) parallel or independent work,
one checking another without seeing how it was made, (3) tool overload or
conflicting instructions skills can't fix.

| Agent | Verdict | Why, in one sentence | Evidence | Confidence |
| --- | --- | --- | --- | --- |
| orchestrator | `main` | It is already the single loop: one session, one context, and a script (`next`), not a model, picks each step. | `SKILL.md:22-25`, `:72` | medium |
| profiler | `as-tool` | One brief, a draft profile back for the orchestrator to confirm; its research of the repo's config is context nothing needs later (1). | `agents/profiler.md:3` | medium |
| planner | `as-tool` | Reads the code base to plan (57k peak context in 4.21), which the orchestrator must never hold (1). | `agents/planner.md:13`, `SKILL.md:72` | medium |
| plan-critic | `as-tool` | Checks the plan without the planner's reasoning (2). | `agents/plan-critic.md:14` | medium |
| acceptance-tester | `as-tool` | Writes checks from the approved plan before any code exists and proves they fail, unseen by the coder (2). | `agents/acceptance-tester.md:3` | medium |
| coder | `as-tool` | Reads and writes source, which the orchestrator never holds (1). | `SKILL.md:24`, `:72` | medium |
| verifier | `as-tool` | Judges against the conditions, never the coder's account (2), and reads the most of any worker: 84k peak (1). | `agents/verifier.md:3` | medium |
| reviewer | `as-tool` | Reviews in a fresh context in parallel with the verifier and CI (2); it is already the merged form of code review, security review and judge. | `agents/reviewer.md:3` | medium |
| code-reviewer | `merge:reviewer` | Three independent readers (2), but the standard lane's `reviewer` already does review and judging in one; whether three readers find what one misses is the panel numbers' question. Worklist item 2. | `agents/code-reviewer.md:3`, `agents/reviewer.md:3` | low |
| review-judge | `merge:reviewer` | Runs after the panel on every pass and exists to judge it, so it goes with the panel (item 2); its security-verify mode goes with item 3. | `agents/review-judge.md:14` | low |
| security-reviewer | `merge:reviewer` | Runs alongside the panel over the same diff on every high-risk pass, the kit's merge test, and the standard lane's `reviewer` already covers security; no metric decides it yet. Worklist item 3. | `agents/security-reviewer.md:3` | low |
| triager | `as-tool` | Untrusted CI logs and PR comments stop at a worker whose job doesn't reward acting on them; the coder, which edits code and runs commands, gets a short required change, never the raw text. Not one of the kit's three reasons (its context is small, 10.6k peak in 4.21), but the maintainer made the boundary a requirement (open question 3). Today the boundary is a rule plus an undo: it has Bash and Write, and `record` reverts any change it made. | `agents/triager.md:16`, `lib/tree_guard.py:28` | medium |
| lookup | `as-tool` | Keeps source out of the orchestrator and answers facts, never verdicts (1). Its saved-profile question has a fixed form: worklist item 3. | `agents/lookup.md:14`, `lib/cmd_next.py:20-24` | medium |
| fixer | `as-tool` | May change `PLAN.md` and acceptance checks, which the coder must never touch: one file would hold conflicting instructions (3). | `agents/fixer.md:12` | medium |

No row is `fold` or `keep`. Every worker already has the as-tool shape the
kit's step 4 builds: one brief, one structured result (the `auto-dev-result`
block, its tokens fixed in `lib/briefs.py` `RESULTS`), and the orchestrator
keeps the conversation. No worker talks to the user. The three `merge` rows are
candidates at `low` confidence, each waiting on numbers the worklist names;
the agent each would merge into (`reviewer`) stays, so its own row
keeps `as-tool`. The one fold is of a question, not an agent: the lookup's
saved-profile check (item 4).

What the coupling map found in the 4.21 traces, and what became of it:

| Merge candidate (100% coupling, 6 of 6 traces) | Now |
| --- | --- |
| `define` + `define-reviewer`, `define-reviewer` + `planner` | folded into `planner` and `plan-critic` in 5.0.0 (#110) |
| `plan-reviewer` + `acceptance-tester` | `plan-reviewer` folded into `plan-critic` in 5.0.0 (#110); the acceptance tester stays and now follows the critic |
| `cleanup` + `verifier` | `cleanup` removed in 5.0.0 (#110) |
| `acceptance-tester` + `coder` | kept apart on purpose: the checks' value is that the coder didn't write them |
| `general-purpose` + `review-judge` | the panel's `/code-review` skill spawns its own subagents (25 in 6 runs, 12% of subagent time), then the judge reads the result: part of item 2 |

In a fixed pipeline every neighbouring pair couples at 100%, so the map can't
tell a shared context from a fixed order. The verdicts above rest on what each
pair shares, not on the coupling number.

Glue that goes away as subagents fold (routers, classifiers, planners, context passing):

- Little. The glue is `autodev.py next` (`lib/cmd_next.py`), `brief`
  (`lib/briefs.py`, `lib/instructions.py`), `record` and the `CONTINUE`
  follow-ups. That is the deterministic workflow code the article and the kit
  both endorse ("fixed steps are a workflow, which is plain code"), not a
  model router, and it stays.
- Item 2 would retire the panel's parts: merging the panelists' reports into
  `findings.md`, the re-votes, and `SLOTS` in `lib/cmd_next.py`.
  `lib/judgment.py` stays, since the standard-risk reviewer builds its report
  with it (`review-build --solo`).

## Prompt notes

What the fold step will need from each prompt: hard limits that belong in tools, persona
to drop, instructions about other agents, router rules that conflict.

- **Some hard limits are in tools, some only in prose.** "Never change a
  repo file" is enforced for four workers: `record` refuses a return that
  changed one and puts it back (`GUARDED` in `lib/tree_guard.py:28`: planner,
  plan critic, review judge, triager). For the verifier, the reviewer, the
  code reviewers, the security reviewer, the profiler and the lookup it is
  prose only. The comment above `GUARDED` says why: the reviewers run side by
  side, so a change can't be pinned on one; the verifier runs the repo's
  tests; a lookup may answer while the user edits the code. A fold moving any
  of these would carry the limit as prose too. Protected paths are enforced by
  `lib/protected.py`.
- **One rule repeated in 11 agent files.** "Write every command out in full:
  literal absolute paths, `git -C`, no `$(…)`, no shell variables" appears
  word for word in 11 of 13 agent files (about 130 tokens each; the planner
  and plan critic have no Bash). It works around Claude Code's permission
  check, which refuses those forms and which auto-dev doesn't control. The
  kit would move the rule into a tool; the nearest auto-dev can do is a
  plugin `PreToolUse` hook (`hooks/hooks.json`) that denies those forms with a
  message saying how to write the command. Open question 5.
- **No persona or voice** in any worker.
- **Instructions about other agents** are boundaries, not routing: the plan
  critic doesn't see the planner's reasoning (`agents/plan-critic.md:14`);
  lookup leaves verdicts to the verifier and reviewers (`agents/lookup.md:14`).
  None says "ask the orchestrator to call X".
- **The one known conflict** is the reason the fixer is separate: the coder
  never edits an acceptance check, the fixer does when the user says so.

## Evals

Filled in during step 1.

Decided with the maintainer so far (2026-12-03), from open questions 1 and 2:

- **Where the numbers come from.** The fixture's seeded-defect tasks for the
  panel (item 2): a direct A/B on known defects instead of waiting for 20
  real high-risk runs. Real 6.0.0 use for the triager's class rate (item 1)
  and the saved-profile lookup (item 4), which one repo can't answer. The
  measured set stays the keep/revert check for any change.
- **Order.** Benchmark 6.0.0 against 5.3.0 (`5ced9ba`, untagged) first, as
  the worklist's baseline, before building any item.
- **Tasks and reps.** The speed-up benchmark's t1 (trivial), d1 (seeded
  second caller) and t3 (medium), graded by their hidden tests; one rep per
  task and version, with the kit's rerun procedure when a result is unclear.
- **Model.** The orchestrator runs on `sonnet` (medium effort) on every arm;
  workers on their frontmatter models. Record the model ids each run used.
- **One run at a time.** No two runs in parallel, across versions too: they
  compete for the machine and for the session's rate limit.
- **Keep the transcripts.** Copy each run's subagent transcripts out as soon
  as it ends: the 4.21.0 ones were deleted after 30 days, mid-audit.
- Before the paid runs: bring the benchmark harness up to 5.3.0 and 6.0.0,
  start both arms from the same saved profile, and check in the probe that a
  headless 6.0.0 run can send a follow-up to the same worker (`SendMessage`).

| Eval | What it measures | What to do with it |
| --- | --- | --- |
|  |  |  |

Main metric:

Gaps noticed:

Chains with no task (from `chain_coverage.py`):

Break map: which tasks would notice each kind of break. "none" is a gap to raise.

| What could break | Tasks that would notice | Gap, and the task to add |
| --- | --- | --- |
| Dropped handoff |  |  |
| Lost rule |  |  |
| Shortcut |  |  |
| Wrong pick |  |  |
| Unwanted write |  |  |
| Lost thread |  |  |
| Unhappy path |  |  |

Baseline (variant `baseline`): tasks complete, latency per task, tokens per task, model
calls per task, and how far the score moved between reps.

## Worklist

Merges first, then folds, then as-tool changes. Inside each group the kit
orders by traffic; 6.0.0 traffic is inferred, so these are in order of risk,
lowest first. None is ready to start: each waits for the 6.0.0 metrics
(`lib/metrics.py`: `ci_triage`, `panel`, `lookups`) from real runs, and the
thresholds below are the ones the 6.0.0 plan wrote down (W5). Each is also
held to CLAUDE.md's measured-set rule. There are no as-tool items: every
worker already is one.

- [x] 1. ~~`merge: triager (CI mode) into the coder's correction`~~ · dropped by the maintainer, 2026-12-03 (open question 3): the saving is one Sonnet spawn on red CI, and the cost is untrusted log text reaching the worker that writes code · variant: none · result: not built
- [ ] 2. `merge: code-review panel + review-judge into one reviewer with three lenses (high risk)` · expected verdict: `as-tool` (the `reviewer` shape) · tested on the fixture's seeded tasks (Evals, above) rather than by the 20-run threshold; includes open question 4 (the skill runs once), with "skill once per pass" as the fallback if the panel stays · variant: · compared with: · result:
- [ ] 3. `merge: security-reviewer (and the judge's security-verify mode) into that reviewer (high risk)` · expected verdict: `as-tool` · only after item 2 holds; no number decides it yet: `metrics.json` would first need the high-risk security findings kept per run · variant: · compared with: · result:
- [ ] 4. `fold: the lookup's saved-profile question into a script` · expected: a script step in `next --repo`, no worker · try when that question is most of the lookups and a script can answer it from the profile and the repo's files · variant: · compared with: · result:

## Changes

One section per change, filled in as it is made. Copy this block.

### Item <n>: `<change>` (variant `<vN>`, branch or commit)

Comparison with `<last kept variant>`: the table from `compare.py`, and tokens used next
to the estimate.

- Tasks that changed score, each with its cause from the trace:
- Tasks that changed route but not score, and what the new route costs:
- What was edited in the main agent's prompt and tool list:
- Checked with no model (unit tests, direct tool calls):
- Reruns, if any: variant names, the commit each side ran on, and each task over all reps:
- Skipped or not measured:
- Decision (who, when): keep / fix / revert
- Left open after the decision:

## Open questions for owners

1. **Where do the 6.0.0 numbers come from?** No 5.x or 6.0.0 run's
   `metrics.json` or transcripts are on this machine. The worklist waits on
   them. Is the plan to collect them from real use after the release, or from
   measured-set runs now?
2. **Which eval is the main metric?** The measured set (evals 5, 2, 1, 60,
   graded by `evals.json` expectations, with `tools/compare-metrics.py` on
   `metrics.json`), or the speed-up benchmark, whose `grade.json` runs hidden
   tests on the result (closer to the kit's "did the task get done")? Either
   needs a small adapter to the kit's `results.jsonl` before `compare.py` and
   `estimate.py` can read it.
3. **Is the triager's boundary a requirement?** Answered 2026-12-03: yes.
   Untrusted CI log text never reaches a worker whose job is to write source,
   so item 1 is dropped. The boundary stays as it is (a rule, plus `record`
   reverting a change); taking Write from the triager was offered and not
   taken.
4. **Could the panel's `/code-review` return less?** Its nested subagents were
   12% of subagent time in 4.21 (a correction's re-review already skips the
   skill, `agents/code-reviewer.md:88`). The kit asks this before accepting a
   context as earned. Answered 2026-12-03: folded into item 2. One reviewer
   runs the skill once; if item 2 fails and the panel stays, the fallback is
   to run the skill once per pass and give all three panelists its findings.
   Also found here: 6.0.0's token hook (`spawn-tokens.py`) counts only an
   `auto-dev:` worker's own transcript, so the agents these skills spawn are in
   no `metrics.json` (about a quarter of the panel's input tokens in 4.21).
5. **Could a plugin hook carry the command-form rule** (prompt notes), so 11
   agent files don't? Answered 2026-12-03: no, leave it. About 130
   tokens a spawn is small next to a worker's context, and the paragraph
   prevents the refused command where a hook would only catch it after a
   wasted turn. Revisit only if runs show workers often hitting refusals.
6. **Is the orchestrator's own lookup used?** None ran in the six 4.21 runs.
   Answered 2026-12-03: no action. It is the orchestrator's only route to a
   fact about the code, and costs nothing unused; 6.0.0's `metrics.json`
   (`lookups`) reports how often it runs, and no data is reported as none.

## Left as it is, and why

- No `keep` rows: no worker talks to the user, and no outside party owns one.
- The triager, both modes: untrusted text stays out of the coder (open
  question 3, worklist item 1 dropped).
- Considered and dropped by the 6.0.0 findings, and the audit agrees: the
  planner into the coder (the checks must come from the plan before the
  build), the fixer into the coder (conflicting instructions), the triager's
  human mode into anything (untrusted text, no write access), the verifier or
  acceptance tester into anything (independence), and one loop for the whole
  pipeline (the orchestrator would hold the code, ending the checkpoints and
  every judge's independence).
