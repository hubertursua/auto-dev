# Plan: auto-dev 6.0.0

## Goal

Make a run cheaper and faster without making it less trustworthy, by applying
the article in `01-findings.md` where auto-dev's own evidence supports it:
measure each spawn, remove a duplicate worker, stop loading instructions a
spawn doesn't use, and stop a worker's follow-up job from starting cold.

6.0.0 does not remove an independent judge. The folds that could (the review
panel, the triager's CI mode, scripted lookups) get their evidence collected
in this release and are decided in the next.

## What ships

| # | Workstream | Type | Behavior change | Depends on |
| - | ---------- | ---- | --------------- | ---------- |
| W1 | Measure each spawn: wall time and tokens in `metrics.json` | `feat` | none to the pipeline's steps | — |
| W2 | One security reviewer agent, with a slot for sensitive paths | `refactor` (removes an agent type) | none to what is reviewed | — |
| W3 | Instructions on demand for the verifier and the acceptance tester | `refactor` | none intended; guarded by tests and evals | W1 for the before and after numbers |
| W4 | Continue a worker for its own follow-up job | `feat` | a follow-up may go to a worker that is already warm | W1 |
| W5 | Evidence for later folds: panel, triager, lookup numbers in `metrics.json` | `feat` | none | W1 |
| W6 | The release PR | `feat!` | schema 6; a 5.x run does not resume | all |

## Order

```
W1 ──┬── W2 ──┐
     ├── W3 ──┼── W4 ── W6
     └── W5 ──┘
```

- W1 goes first and alone. W3, W4 and W5 all read or extend what it adds.
- W2, W3 and W5 can then be built in parallel, by separate builders on
  separate branches. They share three files (`lib/briefs.py`,
  `tools/check-repo.py`, `README.md`); whichever merges second merges the
  release branch into its own first.
- W4 goes after W3, because both change how a brief is written and W4's test
  walks the happy path that W3 must leave alone.
- W6 is last.

## Release mechanics

`CLAUDE.md` (*Branches, commits and PRs*) is the authority. In short:

- Cut `feat/release-6-0-0` from an up-to-date `main`, with this folder on it.
- Each workstream is one PR **into the release branch**, from a branch named
  `<type>/<short-kebab-description>`, titled `<type>: <summary>`. It does not
  bump `.claude-plugin/plugin.json` and does not edit `UPGRADING.md`. Its
  Summary carries an `Upgrade note:` line when a user needs to know.
- Every PR updates `README.md` in the same PR where the table in `CLAUDE.md`
  says so, and updates the eval expectations when behavior changes.
- Before every push: `ruff check .`, `python3 tools/check-repo.py`,
  `python3 tools/run-tests.py`, and `python3 tools/check-identity.py`.
- Before a PR opens, a fresh agent that did not write the change reviews the
  branch's diff against `CLAUDE.md`. Its findings are fixed in new commits and
  the PR's Testing section says the review ran.
- Squash merge only. Whether the orchestrator merges a workstream PR into the
  release branch itself, or the maintainer does, is the maintainer's call
  (decision D4). The release PR into `main` is always the maintainer's.
- W6 opens the release PR into `main`, titled with the version, and writes
  the *Upgrading from 5.3* section from the collected `Upgrade note:` lines.

## How a change is measured

The article's rule is: build an end-to-end eval, change one thing, compare,
and look at which tasks flipped. Applied here:

1. **The measured set.** Pick four pipeline evals from
   `skills/auto-dev/evals/evals.json` that start a fresh run: one small
   standard-risk task, one standard-risk task whose build needs a correction,
   one high-risk task, and one run that crosses a checkpoint. Name them in
   W1's PR and use the same four for the whole release.
   W1 named them (ids in `skills/auto-dev/evals/evals.json`):

   | Eval | Role in the set | Notes |
   | ---- | --------------- | ----- |
   | 5 | small, standard-risk | one file, one behavior |
   | 2 | standard-risk, the correction path | no fresh-run eval forces a correction; eval 2's expectations cover one. Read `rounds.spent` in each run's `metrics.json` to see whether one ran, and compare like with like |
   | 1 | high-risk | an access rule: the panel, the judge and the security reviewer |
   | 60 | crosses a checkpoint | no eval crosses one on its own: add `checkpoint_events: 25` to the `.auto-dev.yml` on its base branch after `eval-run.py setup`, and continue each checkpoint in a fresh session as the evals' notes say. Its own expectations still hold |

   Compare runs with `python3 tools/compare-metrics.py <before.json> <after.json>`.
2. **The baseline.** Once W1 has merged into the release branch, run the
   measured set twice on it. That is the 5.3 pipeline with the new metrics.
   Save the eight `metrics.json` copies outside the repo.
3. **After each of W3 and W4**, run the measured set twice again and compare,
   per eval: which expectations passed, spawns by worker, wall time by
   worker, tokens by worker, rounds spent, stops, refusals.
4. **Keep rule.** A change is kept as the default when no expectation that
   passed in both baseline runs fails in either run after it, and total
   tokens or total wall time went down. Otherwise W3's change is reverted,
   and for W4 the builders stop and tell the maintainer (D3).
5. **If the evals can't be run.** The fixture repo exists (D1), so this
   should not happen. If a session can't reach it, or can't drive the
   interactive gates the evals need, the PR's Testing section says which
   evals were not run and why, and the orchestrator tells the maintainer
   before the release PR opens. A change is never described as measured when
   it wasn't.

Each run of an eval gets its own branches with `tools/eval-run.py setup`, and
the run's PRs, branches and clones are removed with `tools/eval-run.py
cleanup` once scored. Never create or delete a repo per eval.

## Rules every workstream keeps

These come from `CLAUDE.md`; they are listed because these workstreams are the
kind that break them.

- **The spawn budget.** The standard-risk happy path takes 4 spawns to the
  first push and 6 to ready-for-review, and `LeanTest` in `tests/test_next.py`
  pins it. No workstream adds a spawn to that path. A continued worker (W4)
  counts as a spawn.
- **Language-agnostic.** No stack's commands, paths or syntax in an agent
  file, a template, a script or an eval. Examples are in TypeScript and
  labelled.
- **Fail safe.** "Could not measure" is a null in `metrics.json`, never a
  guess and never a stopped run. "Could not continue the worker" is a fresh
  spawn, never a stopped run.
- **Sync.** The model tables in `SKILL.md` and `README.md` against
  `agents/*.md`; `RESULTS`, `MODE_RESULTS` and the slot lists in
  `lib/briefs.py` against the agent files; `plugin.json` against
  `marketplace.json`. When a workstream adds a sync rule a script can check,
  it adds the check to `tools/check-repo.py` with a test.
- **One rule, one place.** W3 moves text; it must not leave a second copy.

## Why this is a major version

- W2 removes the agent type `security-reviewer-sensitive`.
- W1 and W4 add fields to `state.json` that `next` reads on every step.

A run started on 5.x could be carried over with compatibility code for each of
these. The plan is not to: W6 raises `SCHEMA` in `lib/state.py` to 6, and
`autodev.py resume` answers `OLD-VERSION` for a 5.x run, naming the last 5.x
release to finish it on, as it does today for 3.x and 4.x
(`lib/cmd_resume.py`). That is one small, tested change instead of several
compatibility paths. The maintainer accepted this (D2).

## Decisions, as the maintainer settled them

| # | Decision | Settled |
| - | -------- | ------- |
| D1 | Which fixture repo the evals run against | The maintainer's existing fixture repo, `<owner>/auto-dev-fixture` (the same owner as this repo). Pass it as `--repo`, or set `AUTODEV_EVAL_REPO`. The builders' session needs it attached with push access, and `gh` with the `repo` scope (`workflow` too for the evals that change CI) |
| D2 | May a 5.x run resume on 6.0? | No. A breaking change is accepted: schema 6, and `OLD-VERSION` for a 5.x run |
| D3 | W4's default | On: continuing a worker is the new behavior, with `continue_workers: false` in `.auto-dev.yml` to turn it off. The measured set still runs; if it shows a regression, stop and tell the maintainer rather than shipping it on or flipping the default alone |
| D4 | Who merges workstream PRs into the release branch | The orchestrator, once the three checks, the identity check and the fresh-agent review pass. The maintainer merges the release PR into `main` |
| D5 | How tokens are captured (W1) | Still open, and W1's spike settles it: a hook the plugin ships if it works, else nulls. Never a step the orchestrator must remember |

## Risks

| Risk | What limits it |
| ---- | -------------- |
| W3 drops or changes a rule while moving it | The move is text-for-text; a test rebuilds each mode's full instructions and compares them with the 5.3 agent file's; the measured set runs before and after |
| W4 depends on Claude Code behavior that is only partly documented (a continued worker returns in the background; whether a turn cap restarts; whether it works for a plugin's agent types) | W4 starts with a spike that answers these by trying them. Every continuation has a fresh-spawn fallback. The feature has an off switch |
| A continued worker carries a mistaken belief into its second job | Only a worker's own follow-up is continued, and never a judge's second look at a build: the verifier and the reviewers stay fresh on every pass |
| The token hook reads a transcript format that changes | Tokens are optional: a missing or unreadable number is null and the run goes on |
| Parallel workstreams collide in shared files | Small, named overlap (see *Order*); merge the release branch in before opening the PR |
| The measured set is too small to see a regression | Two runs of each, compared per expectation; W5's numbers keep accumulating from real runs after the release |

## After 6.0.0

W5's numbers decide three folds, each as its own PR in a later release, each
kept only if the measured set holds: the high-risk panel against one reviewer
with three lenses, the triager's CI mode, and scripted answers for the
lookups the pipeline asks in a fixed form. The decision rule for each is in
`workstreams/W5-evidence-for-later-folds.md`.
