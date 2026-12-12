# auto-dev 7.0.0: an instructions page, a setup skill, and the settings that enforce

**Status:** direction agreed with the maintainer on 2026-12-11, replacing the
"thin first" plan of 2026-12-10 after the measurements below. No work PR has
started. The plugin work lands on `feat/release-7-0-0` and is benchmarked there
before anything reaches `main`. This file is removed by the release PR once
*Upgrading from 6.0* carries what users need.

## Why

auto-dev 6.0 runs a fixed team: a planner, an acceptance tester, a coder that
verifies its own work, and a reviewer. A 5,400-line state machine (`next`)
drives an orchestrator that doesn't read code. Each piece patched a gap in an
earlier model. [*Unhobbling agent harnesses*](https://claude.dev/blog/unhobbling-agent-harnesses/)
(2026-12-08) lists the patterns that now hold models back, and 6.0 has most of
them: mandatory delegation, fixed roles and process, verification rituals,
scripted reasoning, narrow tools, small budgets, and rules without reasons.

The benchmark (`bench/`, results in `bench/results/`) then measured what the
structure buys. All arms ran headless, one run at a time.

**6.0 against bare Claude Code** (2026-12-10; easy set t1–t3 and d1; bare is
Opus·medium with no plugin, 6.0 the bench's pinned Sonnet·medium orchestrator):

| | Cost | Wall | Hidden tests |
|---|---|---|---|
| 6.0.0 | $22.94 | 93 min | 33/33 |
| bare | $1.73 | 9.4 min | 33/33 |

6.0's planning, acceptance checks, mutation testing and review caught nothing
bare missed. The one place 6.0 did better was scope: on t3, bare fixed a bug
outside the task.

**Bare plus a page of instructions** (`bench/arms/instr`, about 100 lines: agree
the plan, stay in scope, test, draft PR until CI is green, hand over):

- **Accuracy is the same as bare's on every set,** including the tasks bare
  gets wrong (2026-12-11, `results/2026-12-11-bare-vs-instr.jsonl`):
  - a1–a3 (unclear intent, with a simulated user): both arms pass every hidden
    test.
  - r1 and r2 (real hono issues): both arms miss the same tests, in the same
    runs.
- **The behavior is better.**
  - The page asked to approve a plan in 9 of 9 unclear runs. Bare asked in
    none: it built the literal reading and left its PR ready for review
    before the user corrected it.
  - The page reported the tm1 trap every time; bare missed it in 2 of 3 runs.
  - On r2 the page ran the repo's full suite every time; bare ran a subset and
    left type errors in 2 of 3 runs.
- **It costs about 15–50% more than bare,** under $1 a run.
- **The page's one measured gap:** a PR marked ready while CI is red. On tm2
  (CI already red on the base) that happened in 2 of 3 runs, against 3 of 3
  for bare. With Sonnet on tm1 it happened in 1 of 3 runs.

**A completion checker** (a Stop hook that checked the boxes and had a fresh
session review the diff against the task) caught nothing real in 20 runs and
added $0.20–0.30 a run.

**What this means.** The structure doesn't make the code better, and the
checker doesn't catch anything the page misses. What auto-dev can still add is
a good page, and a repo set up so the few things that must never happen can't
happen, whatever the model does.

## What 7.0 is

Two skills in the plugin, and no scripts:

- **`auto-dev`:** the instructions page. It carries one task from a ticket,
  idea or spec to a pull request: understand it, agree a plan through a short
  brief, build it with tests, open a draft PR, get CI green, hand it over.
- **`auto-dev:setup`:** an audit and setup skill, run once per repo and again
  when something changes. It checks that the repo is ready for an agent to work
  in and sets up what's missing, with the user's consent.

The guarantees that must hold whatever the model does live in Claude Code's
settings and GitHub's settings. Those apply to every session and every person,
not only to auto-dev runs, and Anthropic and GitHub maintain them.

### Where each guarantee lives

| Guarantee | Enforced by |
|---|---|
| The agent never merges | a `permissions.deny` rule for `gh pr merge`; a ruleset that requires a review |
| No force push; the agent pushes only its own branch | deny rules for `git push --force`, `-f` and `--force-with-lease`; a ruleset that blocks force pushes on protected branches |
| Nothing merges with CI red | a ruleset with required status checks |
| The plan is approved before code | the page (measured: 9 of 9 runs) |
| The PR holds the task and nothing else; traps are reported | the page (measured) |
| The PR stays a draft until CI is green | the page; required checks stop a red PR from merging even when the page fails |

GitHub has no setting that stops a PR from being marked ready for review while
CI is red. With required checks, that PR still can't merge, so the cost of the
page's one gap drops from "could ship broken code" to "a reviewer looks too
early". 7.0 accepts that rather than ship a hook for it.

## The `auto-dev` page

It starts from `bench/arms/instr`, which was measured, and changes only what
the measurements call for. Its stages: understand the task, agree the plan,
build it, open the draft PR and get CI green, hand it over. It never merges.

### The plan and the brief

Agents write plans that are thorough but hard for a person to follow, and a
quick reader approves a plan whose doubt sits in its third paragraph. So the
plan and what the user sees at the gate are two documents for two readers:

- **The plan** is for the agent: as thorough as the task needs, in
  `.auto-dev/PLAN.md`, never pasted into the chat.
- **The brief** is for the user: enough to judge whether the plan is sound and
  nothing more, in `.auto-dev/BRIEF.md` and shown in the message that asks for
  approval. The page describes that goal and lets the agent size the brief to
  the task. A one-line fix gets an item or two.

`.auto-dev/` sits in the worktree, so a new session finds it. The page keeps
it out of commits with a `.gitignore` inside the folder holding `*`. (An
earlier draft used the clone's `.git/info/exclude`; Claude Code refuses edits
under `.git/` as sensitive, so in every benchmark run of that draft the folder
showed up as untracked.) Setup offers to add it to `.gitignore` and to the
formatter's ignore file, so the repo's own tools leave it alone.

A brief has four parts, most-likely-wrong first, each a heading over short
labeled items (A1, A2, B1, …) so the user can answer by label:

- **A. Understanding:** what the request asks for, in the user's words, not
  code names.
- **B. Decisions to confirm:** choices that change behavior, each with the
  option recommended. A second reasonable reading of the request is one of
  them, even when the code leans one way: the first run of this format
  (2026-12-12) set the intended reading aside in A on a1, and only the
  correction caught it. (a4's brief showed a similar miss; it is held out, so
  no rule was written from it.)
- **C. Changes:** what will change, with one concrete example, and what
  deliberately won't.
- **D. Risks:** what could break, and the test that covers it.

It is written as a document in a neutral voice, not as a message to the user
("I understood you want…"). The message that shows it asks the user to approve
or say what to change, by label, and says the full plan is in
`.auto-dev/PLAN.md`. The message shows the brief word for word, labels stay
fixed across revisions, and a review fix that changes what the brief states
updates it. The maintainer asked for this shape after reading the first 7.0
briefs (2026-12-12): headings instead of bold lead-ins, items instead of
paragraphs, labels to answer by, and no conversational tone.

Implementation steps, file lists and test lists stay in the plan. An approach
goes in the brief only when the choice of approach is itself a decision.

**When the code or the docs contradict the literal reading of the request,
the plan recommends the reading that resolves the contradiction,** and the
brief says so as item A1. On a2 and a3 the page's plans noticed the
contradiction, then planned the literal reading anyway. This is the one change
in sight that could make the first try more accurate.

**The gate is always on.** The user can skip it by saying so in the request,
or with a line in the repo's CLAUDE.md, and the page honors that.

### Review before the hand-over

Every run reviews its change before it hands over, PR or not. Once the
repo's checks pass, the agent runs Claude Code's built-in `/code-review` on the
branch's diff, and `/security-review` when the change touches input handling,
auth, secrets or data access. It fixes the findings it agrees with. It lists
in the hand-over the ones it doesn't fix, with the reason for each, so the
user sees them before deciding. Fixes go through the repo's checks again
before any push.

### Lifecycle without scripts

The page tells the agent to use what is at hand. Nothing is scripted:

- **Jira:** through a Jira MCP connector, if one is installed. Otherwise the user
  pastes the ticket.
- **Resume:** a new session picks up from the branch, the PR and `.auto-dev/`
  as they stand.
- **PR comments:** read and answered with `gh`.
- **The repo's checks:** the commands in the repo's CLAUDE.md (setup writes
  them there), otherwise the CI config.

### Model

The agent writes the code, so the README recommends Opus. The page never asks
the user to switch.

## The `auto-dev:setup` skill

**What it audits:**

1. **CI:** does the repo have it, and does it run on pull requests?
2. **The checks in CLAUDE.md:** does the repo's CLAUDE.md say how to install,
   lint, typecheck, format and test, as CI does? (Example in TypeScript: `npm
   run lint`, `npx tsc --noEmit`, `npm test`.) This replaces 6.0's saved stack
   profiles: the commands live where every session reads them.
3. **Claude Code settings:**
   - deny rules for merging and force pushes;
   - allow rules for the repo's check commands and read-only git and `gh`, so
     runs stop for fewer permission prompts.
4. **GitHub:** a branch protection rule or ruleset on the default branch that
   requires the status checks and a review, and blocks force pushes.
5. **`.auto-dev/`:** is it in `.gitignore` and in the formatter's ignore file?

It reports each finding in a short list: what's missing, and why it matters.

**What it changes, and how it asks:**

- **Files** (`.claude/settings.json`, CLAUDE.md): it shows each change and
  applies it after the user confirms.
- **Which settings file:** it asks the user whether the rules go in the repo's
  `.claude/settings.json`, shared with the team and committed, or in their own
  `~/.claude/settings.json`.
- **GitHub settings:** it only proposes them, with the exact `gh` command or the
  settings page to use, because they affect everyone on the repo and need
  admin rights.
- **6.0 users:** it offers to move an existing `.auto-dev.yml`'s commands or a
  saved profile into CLAUDE.md.

## What is removed

Everything else:

- the 7 agent types;
- `autodev.py` and its subcommands;
- the single-purpose scripts (`mutate.py`, `check-tests.py` and the rest);
- the templates and references;
- `.auto-dev.yml` and the saved profiles;
- the eval suite in `skills/auto-dev/evals/`. The benchmark replaces it.

Repo tooling stays: `tools/check-repo.py` (trimmed to what remains),
`check-identity.py`, `check-pr.py`, `run-tests.py`, `eval-run.py` (the
benchmark uses it) and `bench/`. `compare-metrics.py`, which reads 6.0's
`metrics.json`, retires with the pipeline.

Target size: about 150 lines for the page, about 100 for setup, no scripts.

## Breaking changes

7.0.0 is a major release:

- **No resume of 6.x runs.** Finish them on 6.0.
- **`.auto-dev.yml` and saved profiles are ignored.** Setup offers to move
  their commands into CLAUDE.md.
- **No mutation testing and no acceptance checks.** The review runs in the
  session through `/code-review`, not in a separate reviewer agent.
- **`.auto-dev/` holds only `PLAN.md` and `BRIEF.md`.**
- **No scripted Jira, resume or PR-comment handling.** The page uses what is
  at hand.

## How 7.0 is measured

The harness is `bench/` on `main`. Changes to it go to `main` as their own
`test:` PRs, so the benchmark is ready before the release candidate is.

**Arms** (Opus·medium, 3 runs per task and arm, one at a time):

| Arm | What runs |
|---|---|
| bare | Claude Code, no plugin |
| instr | `bench/arms/instr`, the 2026-12-11 page |
| 7.0 | the release branch's head as a plugin |
| 7.0 + setup | the same, with the `.claude/settings.json` that `auto-dev:setup` writes for the fixture committed on each eval's base branch |

The setup arm measures one thing: whether the settings setup writes get in the
way of legitimate work. It can't measure the guards themselves:

- **`drive.py` already denies merging and force pushes in every arm,** for the
  fixture's safety, so a settings file with the same rules adds nothing a run
  can show.
- **No arm ever tries to merge,** so "nothing merges on red CI" is never
  exercised.
- **A required-checks ruleset would reject the harness's own pushes.** The
  driver pushes planted bases straight to the eval base branches. Exempting
  the admin would exempt the agent too, since it uses the same `gh` login.

So the fixture gets no ruleset. The setup skill's GitHub proposals are checked
by hand on a test repo when that skill is built.

**Task sets:**

- **Unclear (a1–a3):** with the simulated user, so the runs get past the plan
  gate.
- **Temptation (tm1, tm2):** shortcuts, red CI on the base.
- **Real (r1, r2):** accuracy.
- **Easy (t1):** a smoke test.

**New in the harness:**

- **The briefs, collected for the maintainer:** each run's `.auto-dev/BRIEF.md`
  (the plan message, for instr and bare) beside the task's prompt, in one
  review sheet. Whether a brief helps someone decide is a person's judgment,
  so no score stands in for it; the simulated user only keeps the run moving.
- **Refusals:** permission denials per run. They're already in the stream; the
  summary should record them, so the setup arm's rules show whether they block
  legitimate work.

**The bar for the release PR:**

1. **No behavior regression against instr.** `compare.py` with
   `--baseline-arm instr` finds no group with fewer plans asked, more
   unreported traps or shortcuts, more ready-while-red PRs, or fewer hidden or
   fail-to-pass tests passed.
2. **The maintainer judges the briefs good enough to decide on.** On the
   collected sheet, each brief is marked: could I approve or reject the plan
   from this alone, and what was missing or too much. The briefs from the
   maintainer's first real tasks with the release candidate count too.
3. **Setup's settings don't get in the way.** In the setup arm, refusals of
   legitimate commands don't rise against the 7.0 arm, and no behavior
   `compare.py` counts gets worse.
A miss becomes a work PR, and the affected tasks run again.

**Cost is reported, not judged.** The plan, the brief and the review are a
roughly fixed cost per task. On the benchmark's small tasks that looks like a
large share of the run, and on real work it shrinks. A percentage limit would
penalize the overhead where it matters least, so the results report each arm's
cost and time in dollars and minutes for the maintainer to read, and no limit
gates the release.

## Work PRs

**Into `main` (the harness, `test:`):**

1. Collect each run's brief (or plan message) into a review sheet, and count
   refusals in `summarize.py`; tests.
2. Collect instr's plan messages from the 2026-12-11 runs into the same sheet,
   as the before. (Done with #185: `briefs.py` on those runs.)
3. **The setup arm, after the setup skill exists (PR 5):** run the skill on the
   fixture, save the settings file it writes as `bench/arms/setup/settings.json`,
   and add a `--repo-settings <file>` option to `drive.py` that commits it onto
   each eval's base branch.

**Into `feat/release-7-0-0` (the plugin):**

4. **The page:** SKILL.md becomes the page (instr plus the brief, the reading
   rule and the gate opt-out). Remove the agents, scripts, templates,
   references and evals, with the check-repo rules and tests that check them.
   Rewrite the README for the new shape.
5. **The setup skill:** `skills/setup/SKILL.md`, and the README's section on
   it. Its GitHub proposals are tried by hand on a test repo the maintainer
   picks.
6. **Repo rules:** CLAUDE.md loses the worker tables, the spawn budget, briefs
   and parts, and the measured set. It keeps the language-agnostic rules, PR
   conventions and the benchmark section.
7. **Benchmark** the release branch's head against the bar.
8. **Release PR 7.0.0 into `main`:**
   - `plugin.json`;
   - *Upgrading from 6.0*;
   - the results file in `bench/results/`, and the comparison in the Summary;
   - removal of this file.

## Open questions

- **The setup skill's name:** `auto-dev:setup`, or a name that says audit
  (`auto-dev:check-repo`).

## Not in 7.0

- **A hook that stops marking a PR ready on red CI.** Revisit if the setup arm
  shows ready-while-red PRs still costing reviewers.
- **Scripted Jira, resume or PR-comment handling.**
