# Single loop plan

The single agent loop kit's step 0 (audit), run on auto-dev 6.0.0. The kit is
<https://github.com/anthropics/single-agent-loop-kit>, the companion to
[Building agents: When to fold subagents into your main agent loop](https://claude.com/resources/articles/building-agents-when-to-fold-subagents-into-your-main-agent-loop).
The backing record is `inventory.tsv` beside this file. Like the 6.0.0
planning documents, this folder is planning, not part of the plugin: remove it
before the release PR, or keep it on `main` if later steps of the kit will run.

Audit date: 2026-12-03
Repo and commit: auto-dev, `feat/release-6-0-0` at 5108997 (6.0.0, unreleased)

## Status

- [ ] Verdicts agreed with the person (end of step 0)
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
  duration, input tokens, peak context) and run through
  `scripts/coupling_map.py`. 4.21.0 had workers 6.0.0 no longer has (`define`,
  `define-reviewer`, `plan-reviewer`, `cleanup`) and none of `reviewer`,
  `lookup`, `fixer` or `profiler` ran in them. So per-worker context sizes come
  from those traces where the worker still exists, and every 6.0.0 traffic
  figure is inferred from the code.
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
| orchestrator | `main` | It is already the single loop: one session, one context, and a script (`next`), not a model, picks each step. | `SKILL.md:22-25`, `:72` | high |
| profiler | `as-tool` | One brief, a draft profile back for the orchestrator to confirm; its research of the repo's config is context nothing needs later (1). | `agents/profiler.md:3` | medium |
| planner | `as-tool` | Reads the code base to plan (57k peak context in 4.21), which the orchestrator must never hold (1). | `agents/planner.md:13`, `SKILL.md:72` | high |
| plan-critic | `as-tool` | Checks the plan without the planner's reasoning (2). | `agents/plan-critic.md:14` | high |
| acceptance-tester | `as-tool` | Writes checks from the approved plan before any code exists and proves they fail, unseen by the coder (2). | `agents/acceptance-tester.md:3` | high |
| coder | `as-tool` | Reads and writes source, which the orchestrator never holds (1). | `SKILL.md:24`, `:72` | high |
| verifier | `as-tool` | Judges against the conditions, never the coder's account (2), and reads the most of any worker: 84k peak (1). | `agents/verifier.md:3` | high |
| reviewer | `as-tool` | Reviews in a fresh context in parallel with the verifier and CI (2); it is already the merged form of code review, security review and judge. | `agents/reviewer.md:3` | high |
| code-reviewer | `as-tool` | Three independent readers, each with its own lens (2). Whether three beat one is open: worklist item 2. | `agents/code-reviewer.md:3` | medium |
| review-judge | `as-tool` | Confirms each trigger path in the code itself (1, 2); goes with the panel in item 2. | `agents/review-judge.md:14` | medium |
| security-reviewer | `as-tool` | Fresh context in parallel with the panel (2); the two security reviewer files were merged in #157. | `agents/security-reviewer.md:3` | high |
| triager | `as-tool` | Reads untrusted CI logs and PR comments with no write access to source. That is a permission boundary, outside the kit's three reasons; its context is small (10.6k peak in 4.21), so context alone would not earn it. CI mode is worklist item 1. | `agents/triager.md:16` | medium |
| lookup | `as-tool` | Keeps source out of the orchestrator and answers facts, never verdicts (1). Its saved-profile question has a fixed form: worklist item 3. | `agents/lookup.md:14`, `lib/cmd_next.py:20-24` | medium |
| fixer | `as-tool` | May change `PLAN.md` and acceptance checks, which the coder must never touch: one file would hold conflicting instructions (3). | `agents/fixer.md:12` | high |

No row is `fold`, `merge` or `keep` today. Every worker already has the
as-tool shape the kit's step 4 builds: one brief, one structured result (the
`auto-dev-result` block, its tokens fixed in `lib/briefs.py` `RESULTS`), and
the orchestrator keeps the conversation. No worker talks to the user.

What the coupling map found in the 4.21 traces, and what became of it:

| Merge candidate (100% coupling, 6 of 6 traces) | Now |
| --- | --- |
| `define` + `define-reviewer`, `define-reviewer` + `planner`, `plan-reviewer` + `acceptance-tester` | folded into `planner` and `plan-critic` in 5.0.0 (#110) |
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
- Item 2 would retire the panel's merge, re-vote and judgment code
  (`lib/judgment.py`, `SLOTS` in `lib/cmd_next.py`) for high-risk runs.
- Item 1 would retire the triage file's hand-off into a coder correction.

## Prompt notes

What the fold step will need from each prompt: hard limits that belong in tools, persona
to drop, instructions about other agents, router rules that conflict.

- **Hard limits are already in tools.** "The only file you write is …" is
  enforced by `record`, which refuses a return that changed any other file
  and puts it back (`agents/planner.md:13` and the same line in each read-only
  worker); protected paths by `lib/protected.py`.
- **One rule repeated in 11 agent files.** "Write every command out in full:
  literal absolute paths, `git -C`, no `$(…)`, no shell variables" appears
  word for word in 11 of 13 agent files (about 150 tokens each). It works
  around a permission check that refuses those forms. The kit would move it
  into the tool: the refusal itself saying how to write the command. Open
  question 5.
- **No persona or voice** in any worker.
- **Instructions about other agents** are boundaries, not routing: the plan
  critic doesn't see the planner's reasoning (`agents/plan-critic.md:14`);
  lookup leaves verdicts to the verifier and reviewers (`agents/lookup.md:14`).
  None says "ask the orchestrator to call X".
- **The one known conflict** is the reason the fixer is separate: the coder
  never edits an acceptance check, the fixer does when the user says so.

## Evals

Filled in during step 1.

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

- [ ] 1. `merge: triager (CI mode) into the coder's correction` · try when most triages return `CODE` and the triager's time is a large share of the correction · variant: · compared with: · result:
- [ ] 2. `merge: code-review panel + review-judge into one reviewer with three lenses (high risk)` · try when, over at least 20 high-risk runs, fewer than 1 run in 10 has a finding only one slot raised that the judge kept · variant: · compared with: · result:
- [ ] 3. `fold: the saved-profile lookup into a script` · try when that question is most of the lookups and a script can answer it from the profile and the repo's files · variant: · compared with: · result:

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
3. **Is the triager's permission boundary a requirement?** If untrusted CI log
   text must never reach a worker that can write source, item 1 is off the
   list whatever the numbers say.
4. **Could the panel's `/code-review` return less?** Its nested subagents were
   12% of subagent time in 4.21 (P11b already skips them on a re-review). The
   kit asks this before accepting a context as earned.
5. **Could the permission check carry the command-form rule** (prompt notes),
   so 11 agent files don't?
6. **Is the orchestrator's own lookup used?** None ran in the six 4.21 runs.

## Left as it is, and why

- No `keep` rows: no worker talks to the user, and no outside party owns one.
- Considered and dropped by the 6.0.0 findings, and the audit agrees: the
  planner into the coder (the checks must come from the plan before the
  build), the fixer into the coder (conflicting instructions), the triager's
  human mode into anything (untrusted text, no write access), the verifier or
  acceptance tester into anything (independence), and one loop for the whole
  pipeline (the orchestrator would hold the code, ending the checkpoints and
  every judge's independence).
