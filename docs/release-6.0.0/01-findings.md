# Findings: folding subagents into the main loop, applied to auto-dev

Source: *Building agents: When to fold subagents into your main agent loop*
(Anthropic, 22 October 2026),
<https://claude.com/resources/articles/building-agents-when-to-fold-subagents-into-your-main-agent-loop>.

## What the article says

**The default is one loop.** One model, one context window and an open-ended
tool loop, with skills and tools loaded when needed ("progressive disclosure"),
often beat a multi-agent design on quality, cost and latency. Three reasons:

- An agent that saw every earlier step connects them. Each handoff between
  agents is a lossy summary.
- Loading instructions on demand removes context bloat, which is the usual
  reason teams split work across agents.
- Newer models hold far more in one loop, and a rigid multi-agent structure
  stops them doing more. A simpler loop is also easier to move to the next
  model.

**Keep a subagent when one of these holds:**

1. A single loop shows measured degradation from context bloat.
2. Several tasks must run in parallel, each in a fresh context that is thrown
   away afterwards.
3. A single agent struggles to choose its tools, or its prompt would carry
   conflicting instructions.

The article adds that subagents suit verification, parallel work and separate
permissions.

**Split by context, not by problem type.** Give a subagent a piece of work
that needs little from the rest of the system and returns a compact result:
independent research, components with clean interfaces, black-box
verification. Splitting by problem type or by team gives a "telephone game".

**How to fold.**

- Build an end-to-end eval first, about ten golden examples, graded on the
  final result.
- Start with the most-used subagents. Merge the ones that chain on each
  other's output, touch the same data, or are usually called together.
- An intermediate step: keep the subagent but call it as a tool, so the main
  agent keeps the conversation.
- Fold one subagent at a time and compare the eval with and without it. Look
  at which tasks flipped, not only the score. Run each task more than once:
  the article's example regression showed up in one run of two.
- Move ordering and domain procedure into skills. Move hard limits
  (validation, approval gates, permissions) into tools, which return an
  instruction the model can act on. Keep code for cheap, always-relevant
  context and for mechanical work.
- Tool choice degrades past about 30 to 50 tool definitions in the prompt.

**Cost levers the article names:** prompt caching, trimming input and output
tokens, effort, and model choice, changed one at a time.

## How auto-dev compares

auto-dev is not the design the article warns against. Its orchestrator is not
a router that picks a specialist per problem type: a script (`autodev.py
next`) decides every step, and the orchestrator holds the pipeline and never
the code. Most workers exist for a reason the article accepts.

| Worker | Why it is separate | The article's verdict |
| ------ | ------------------ | --------------------- |
| plan critic | checks the plan without the planner's reasoning | keep: verification |
| acceptance tester | writes checks before the build, unseen by the coder's reasoning | keep: black-box verification |
| verifier | judges the build from evidence, not from the coder's account | keep: verification |
| reviewer, code review panel, review judge, security reviewer | review in parallel with CI, in fresh contexts | keep: verification, parallel work |
| triager | reads untrusted CI logs and PR comments with no write access to source | keep: separate permissions |
| lookup | keeps source and diffs out of the orchestrator's context | keep while the orchestrator runs a whole session; see below |
| profiler | independent research with a compact result, once per repo | keep |
| fixer | may edit `PLAN.md` and acceptance checks, which the coder must never touch | keep: conflicting instructions |

Things auto-dev already does the article's way:

- The orchestrator loads `SKILL.md` and one stage runbook at a time.
- The standard-risk `reviewer` is already a fold of the code review and the
  security review.
- The held-back experiment's instructions reach a worker only on a run that
  has it on (`skills/auto-dev/templates/held-back/`).
- Hard limits live in scripts, which refuse a result and say why
  (`record`, `lib/protected.py`), not in prose a worker might ignore.

## Where the article applies

**1. Nothing measures cost or latency per spawn.** `metrics.json`
(`skills/auto-dev/scripts/lib/metrics.py`) holds counts: spawns by worker,
rounds, stops, refusals, review findings. It holds no wall time and no
tokens. The article's method is "fold one, compare", and today there is
nothing to compare. This comes first. (Workstream W1.)

**2. Two agent files are one agent.** `agents/security-reviewer.md` and
`agents/security-reviewer-sensitive.md` differ in the name, the description,
one sentence ("Weight the sensitive paths `PLAN.md` names hardest.") and the
result block's `worker:` line. Same model, effort and tools. One file with a
slot does the same job and cannot drift. (W2.)

**3. Worker prompts load everything up front.** An agent file's body is the
worker's system prompt, sent on every spawn. `agents/verifier.md` is 695
lines, about 600 of them in one task section that covers the checks, the
probes, the old-code runs, mutation and the running-app pass, whether or not
this run or this pass uses them. `agents/acceptance-tester.md` is 401 lines
and carries three modes; each spawn uses one. This is the context bloat the
article's progressive disclosure removes, and the held-back slot already
shows the mechanism. (W3.)

**4. A follow-up job starts cold.** When the plan critic asks for a revision,
a fresh planner re-reads the ticket and the code. When the verifier or the
reviewer leaves something open, a fresh coder re-learns the change it is
correcting. When `record` refuses a result, a fresh worker is briefed with
`previous_issues`. Each is a lossy handoff from a worker to its own later
self. Claude Code can send a follow-up message to a finished subagent, which
continues with its context intact and can read its warmed prompt cache. (W4.)

**5. Some folds need numbers first.** Three more candidates are plausible,
and none should be made on a hunch. (W5 collects the numbers.)

- *The high-risk review panel.* Three code reviewers, a judge and re-votes,
  against one reviewer carrying the three lenses. The number that decides it:
  how often a finding raised by one panelist alone is kept.
- *The triager's CI mode.* Its output feeds straight into a coder correction,
  which is the chain the article says to merge. Against that, it reads
  untrusted logs without write access, runs on a cheaper model, and three of
  its five verdicts (infrastructure, flaky, missing secret) never reach the
  coder. The numbers that decide it: how often it runs, how long it takes,
  and how often it returns `CODE`.
- *`lookup`.* It protects the orchestrator's context, but every answer is a
  lossy summary from the smallest model. Questions the pipeline asks in a
  fixed form, such as whether a saved profile's gate tools are adopted
  (`skills/auto-dev/references/profiles.md`), may be answerable by a script.
  The numbers that decide it: which questions are asked, and how often.

## Considered and dropped

- **Planner into coder.** A small task could plan and build in one context.
  Dropped: the acceptance checks are written from the approved plan before
  the build, and that order is what makes them independent of the code.
- **Fixer into coder.** Same model and tools. Dropped: the coder's file says
  it never modifies an acceptance check, and the fixer's job includes
  changing one when the user says so. One file would carry conflicting
  instructions, the article's third reason to keep a subagent.
- **Triager's human mode into anything.** It reads PR comment text, which is
  untrusted, and it has no write access to source. Keep it.
- **Verifier or acceptance tester into anything.** Their value is that they
  have not seen the other worker's reasoning.
- **One loop for the whole pipeline.** The orchestrator holding the code
  would end the checkpoint design and the independence of every judge.
