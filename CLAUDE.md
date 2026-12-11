# auto-dev — notes for agents working on this repo

This repo is the auto-dev plugin: an orchestration skill (`skills/auto-dev/`) and
its worker agent types (`agents/`). Most of it is Markdown that another agent
follows; the rest is helper scripts (`skills/auto-dev/scripts/`): `autodev.py`, the one
entry point, with its shared code in `scripts/lib/`, and the single-purpose
scripts it and the workers call. `README.md`
is the user-facing description of the pipeline, and it is the file most often
left stale.

## Before every push

Run all three from the repo root. CI (`.github/workflows/checks.yml`) runs the
same on Python 3.9 and 3.13, and a PR isn't ready until they pass.

```
ruff check .                              # lint (config: ruff.toml)
python3 tools/check-repo.py               # files agree with each other
python3 tools/run-tests.py                # helper-script tests, a process per test class
```

`run-tests.py` runs the test classes in parallel, one per CPU; `python3 -m
unittest discover -s tests` runs the same tests one after another.

Once per clone, turn on the pre-commit hook with `git config core.hooksPath
.githooks`. It runs `python3 tools/check-identity.py --staged`, which fails when
a staged file names the person committing: their git name or email, the email's
local part, their login name or the GitHub username gh is logged in as. Only
the repo's `<owner>/<repo>` slug and the plugin's author and owner names in
`.claude-plugin/*.json` may name them. Write a role ("the maintainer") or a
placeholder instead. It isn't in CI, because a runner's identity is its own;
without the hook, run it yourself before a push (without `--staged` it reads
the files on disk, untracked ones included).

`tools/check-repo.py` catches drift a reviewer would miss: the model tables in
`SKILL.md` and `README.md` against `agents/*.md`, paths the docs name that don't
exist, an `evals/files/` fixture `evals.json` names that doesn't exist, a script
the README doesn't mention, a script that isn't executable, a `SKILL.md`
description over Claude Code's 1024-character limit, an agent file or an
instructions part that tells a
worker to run `cd … && git`, a `$(…)` substitution or a shell variable, or
asks for a prose summary nothing reads, a part file `PARTS` doesn't name (or
one it names that doesn't exist, or a slot in it `brief` doesn't fill), a
path from one person's machine (`/Users/<name>`, a folder of your own under
`~`), a script `hooks/hooks.json` runs that is missing or doesn't always exit
0, and `plugin.json` / `marketplace.json` disagreeing. When you add a sync rule below
that a script can check, add it there.

## Changing a helper script

- **Standard library only**, Python 3.9+ (`validate-config.py`, and
  `autodev.py init`, which reads YAML, may use PyYAML). Users run these with
  whatever `python3` they have.
- **Shared code goes in `scripts/lib/`**, imported by `autodev.py` (and by
  `check-tests.py`, which shares `lib/protected.py` and `lib/testfiles.py`,
  `validate-config.py`, which checks a form's placeholder with
  `lib/cmd_run.py`'s `quoted_placeholder`, the rule `run` applies,
  `check-fresh.py`, which shares `lib/appeared.py`, and `spawn-tokens.py`,
  which shares `lib/metrics.py` and `lib/state.py`). Modules
  there aren't run directly, so they need no shebang, no executable bit and no
  README mention. A new subcommand's docstring is its `--help`, as for a script.
- **Keep the CLI contract.** Each script's docstring is its `--help` and lists
  its exit codes; the skill's docs tell the orchestrator what each code means.
  If you change an exit code or an output line, update the docstring and every
  reference file that quotes it (`grep -rn "<script>.py" skills/`).
- **Add a test** for every fix or new behavior, in the file for what you
  changed: `tests/test_scripts.py` (the single-purpose scripts),
  `tests/test_autodev.py` (`autodev.py`'s other subcommands),
  `tests/test_app.py` (`app`, against throwaway apps written with the
  standard library),
  `tests/test_work.py` (`brief`, `record`, `check-artifact`),
  `tests/test_next.py` (`next`, `pr publish`), `tests/test_parsers.py` (the
  artifact parsers), `tests/test_check_repo.py` (`tools/check-repo.py`),
  `tests/test_check_identity.py` (`tools/check-identity.py`),
  `tests/test_check_pr.py` (`tools/check-pr.py`),
  `tests/test_run_tests.py` (`tools/run-tests.py`),
  `tests/test_compare_metrics.py` (`tools/compare-metrics.py`),
  `tests/test_eval_run.py` (`tools/eval-run.py`),
  `tests/test_bench.py` (`bench/`: the task sets, `drive.py`'s start,
  `summarize.py` and `compare.py`) or
  `tests/test_eval_fixtures.py` (the eval fixtures;
  regenerate them with `AUTODEV_WRITE_FIXTURES=1 python3 -m unittest
  tests.test_eval_fixtures`), and check that it fails without your change. A
  library step `next` runs in-process, with no subcommand of its own (the PR
  body's generate and lint, a gate's summary), is tested through
  `tests/lib_cli.py`. Tests run the script as a subprocess,
  the way the pipeline does, and build throwaway git repos in a temp dir. A
  command that calls `gh` is tested against `tests/fake_gh/gh`, which plays
  back the responses the test scripts; never call the real GitHub from a test.
- **Fail safe.** "Could not run" is exit 2, never a pass. Never leave the user's
  tree changed (see how `mutate.py` backs up and restores).
- Keep the file executable and its `#!/usr/bin/env python3` line.

## Changing the skill's Markdown

- `SKILL.md` is the spine the orchestrator always holds; keep detail in
  `references/` and point to it. A worker's instructions are its agent file
  (`agents/<name>.md`) and the parts its brief carries, never a reference
  file: the orchestrator doesn't read them, and `autodev.py brief` puts them
  in place. The agent file holds what every spawn of the worker needs (its
  limits, how it is briefed, the result block). Instructions for one mode, or
  for a step a run's settings turn off, may live in
  `skills/auto-dev/templates/instructions/<worker>/<part>.md`: a line of the
  agent file that holds only the part's slot (`{{part_<name>}}`) marks where
  it goes, `PARTS` in `skills/auto-dev/scripts/lib/instructions.py` says when
  it applies, and the brief carries the part in full when the spawn needs it
  and `none` when it doesn't. The script decides, never the worker. Move a
  rule into a part word for word, and leave no copy behind; the
  `InstructionsOnDemandTest` in `tests/test_work.py` puts each spawn's
  instructions together and compares them, word for word, with the whole
  instructions in `tests/fixtures/agents-whole/` (every part in its place).
  A deliberate change to a rule edits that fixture the same way, in the same
  PR. An experiment that is off by
  default works the same way: a worker's instructions for it live in a
  template folder of the experiment's own and reach it through a slot that
  reads `none` on every other run, so no brief mentions an experiment that is
  off. Artifact templates and
  the rubric live once, in `skills/auto-dev/templates/`. Say each rule in one place and link to it,
  rather than repeating it (a repeated rule drifts).
- After editing a rule, grep for other places that state it
  (`grep -rn "<key phrase>" skills/ agents/ README.md`) and make them agree.
- Behavior changes need matching eval expectations (`skills/auto-dev/evals/`).
  The full eval suite is slow and needs a GitHub-hosted fixture repo, so PRs
  usually don't run it. Say so in the PR's Testing section. When you do run
  evals, give each one its own branches of the fixture repo with
  `python3 tools/eval-run.py setup --repo <owner>/<name> --run <run> --eval <id>`,
  and once the evals are scored remove the run's PRs, branches, run-named
  secrets and clones with `python3 tools/eval-run.py cleanup --repo
  <owner>/<name> --run <run>`. This needs push access and `gh` with the `repo`
  scope (plus `workflow` to push a CI change). The fixture's CI must run on PRs
  to any branch and on pushes to `eval/**`. Never create or delete a repo per
  eval: deleting one needs a token that can delete any repo the user can reach.
- **The measured set** shows whether a change makes a run cheaper or faster
  without making it worse: evals 5 (small, standard risk), 2 (standard risk;
  may take a correction), 1 (high risk) and 60 (eval 1's task again, set to
  cross a checkpoint), so the set holds two runs
  of the same high-risk task. Give eval 60 the checkpoint at setup: `python3
  tools/eval-run.py setup … --eval 60 --yml <file>`, where the file holds
  `checkpoint_events: 25`, and continue each checkpoint in a fresh session. No
  fresh-run eval forces a correction, so read `rounds.spent` in each run's
  `metrics.json` and compare like with like. Run the set twice before the
  change and twice after, save each run's `metrics.json` copy outside the repo,
  and compare them with `python3 tools/compare-metrics.py <before.json>
  <after.json>` (spawns, seconds and tokens per worker), alongside which
  expectations passed. Keep a change as the default only when no expectation
  that passed in both runs before it fails in either run after it, and total
  tokens or total wall time went down. A change that would fold a worker away
  is decided by the numbers `skills/auto-dev/scripts/lib/metrics.py`'s
  docstring names, and is kept only if the measured set holds.

## The benchmark

`bench/` holds the benchmark: a headless driver that runs one task through
auto-dev (at any ref of this repo, `--plugin-ref`) or through plain Claude Code,
the task sets with their hidden tests, and the baseline results
(`bench/results/2026-12-baseline.jsonl`). Where the evals check each step, the
benchmark checks the finished PR against hidden tests, shortcuts and cost.

The two measure different claims. The measured set above decides a change to
the pipeline's internals (a step, a worker, a brief): it runs the pipeline
before and after, and `tools/compare-metrics.py` reads its spawns, seconds and
tokens. The benchmark judges a release as a whole, against bare Claude Code,
bare + instructions and earlier releases: run the groups `bench/README.md`
(*Benchmark a new version*) names at the release's ref, in a fresh session, and
put `bench/compare.py`'s result in the release PR. `bench/` is not part of the
plugin: `--plugin-ref` leaves it out, and its tasks run against a TypeScript
fixture, so the language-agnostic rules below are for the plugin, not for
the task files. Its house rules (one run at a time, `eval/<run>/` branches only,
cleanup only with the owner's OK) are in `bench/README.md`.

## Keep auto-dev language-agnostic

auto-dev has to work the same in a Python, Node, Go or Elixir repo. It ships no
stack profile: a run learns the repo's stack from the profile saved on the
user's machine, or from the `profiler` worker's research, confirmed by the user
(`skills/auto-dev/references/profiles.md`). Nothing in this repo may assume a
stack. Agents copy what they read, so a rule or example written for one language
becomes a default for every repo.

- **Stack-specific facts live in the run's profile.** Commands, tool names, file
  layouts and test-framework syntax are researched per repo, never written into
  this repo. `SKILL.md`, `references/`, `agents/` and the evals describe the step
  in neutral terms ("the profile's test command", "the framework's skip marker")
  and read the specifics from the run's `profile.md`. Don't add a shipped
  profile back; teach the profiler's brief what to look for instead.
- **A rule for one stack goes through the profile.** If a step needs a tool
  only one ecosystem has, add an optional profile key the step reads, with a
  stack-neutral fallback when it's absent. `symbol_lookup` is the model: the
  `lookup` worker's agent file uses `{{symbol_lookup}}`, which `brief` fills
  from `profile.md`'s Symbol lookup line and which falls back to `grep -n`, and
  the profiler fills it in only when the repo's ecosystem has a code-index tool
  on PATH.
- **Examples are in TypeScript, and say so.** An example that names a command,
  path or code uses TypeScript, a language most readers know, and is labeled
  "example in TypeScript" (or "Filled-in rows are an example in TypeScript." above
  a template). The label goes outside a template block, so an agent filling the
  template doesn't copy it; in a `templates/` file it goes in the first-line
  comment, which agents are told not to copy. Where no example is needed, use a neutral placeholder
  (`<test command>`, `src/<module>`). No other language is allowed.
- **Scripts stay language-blind.** A helper script takes paths and commands as
  input and never hardcodes one stack's test runner or syntax. Where it has to
  recognize code (as `check-tests.py` does for skips and assertions), the
  patterns cover several stacks, with a test for each one you add.
- **Evals and fixtures don't assume a stack.** A setup step says what to plant
  ("mark a test as skipped"), not one framework's syntax; ledger fixtures use
  placeholders such as `<profile>`; trigger queries span several languages.

Before pushing, grep what you changed for one stack's terms
(`grep -rn -i -E "elixir|exunit|mix |credo|dialyzer|\.exs?\b" skills/ agents/`,
and the same for any other stack your change mentions). Each hit should be scoped
to that stack or one example among several.

## Every PR keeps README.md current

If a PR changes how the pipeline behaves, update `README.md` **in the same PR**.
Don't leave it for a follow-up. Before you open or update a PR, compare the diff
against this list and edit each README section it touches:

| If the PR changes…                                         | Update in README.md |
| ---------------------------------------------------------- | ------------------- |
| a phase, its order, or which worker runs it                | *Agent hierarchy* diagram, *What it does* table |
| how the build is verified (spec format, acceptance checks, the coder's evidence, audit, mutation) | *How the build is verified* |
| the size check or the number of worker roles               | *Size check* |
| stages, the checkpoint or the context budget              | *One session, with checkpoints* |
| the reviewer, its effort, security review or rubric        | *Review on the draft PR* |
| a gate, a conditional pause, Jira, CI, or the merge method | *Human gates & integrations* |
| profile research, saved profiles, permissions guidance, or a `.auto-dev.yml` key | *Stack profiles* |
| a script in `skills/auto-dev/scripts/`, or a new tool or dependency | *Dependencies* |
| an agent's `model:` / `effort:`, or a new or renamed agent | *Models and effort* table |
| a file in `.auto-dev/`                                     | *The `.auto-dev/` scratch directory* table |
| a stop condition or the iteration budget                   | *Safety* |
| the repo's folders                                         | *Repository layout* |
| install steps or the plugin/marketplace name               | *Install* |

The README is for someone deciding to use auto-dev or running it: what each
step does and why, not every rule behind it. Keep each section to a summary and
link to the reference or agent file that holds the detail, rather than copying
it in. What changed in a release goes in `UPGRADING.md`, not the README.

A pure wording fix inside `references/` that changes no behavior needs no README
change. If you're unsure, check: would someone reading only the README now be
wrong about something? If yes, fix the README.

## Keep these in sync too

- **Models.** The worker table in `SKILL.md` (_Spawning a worker_), the
  table in `README.md` (_Models and effort_), and each `agents/<name>.md`
  frontmatter must agree on the model, the effort and the turn cap
  (`maxTurns`, `—` in the tables when an agent sets none);
  `tools/check-repo.py` checks all three.
- **Version.** Bump `.claude-plugin/plugin.json` as _Branches, commits and
  PRs_ says (a PR into a release branch doesn't: see **Versioning** there). An
  *Upgrading from X.Y* section in `UPGRADING.md` (newest first) says what
  changed and whether a run in flight can resume on the new version.
- **Descriptions.** `plugin.json` and `marketplace.json` carry the same plugin
  description.
- **Evals.** When behavior changes, update the expectations in
  `skills/auto-dev/evals/evals.json` that describe it. A `state.json` fixture in
  `evals/files/` sits beside the `WORK_LOG.md` generated from it (an
  `old-version*` fixture is the older release's, kept as it wrote it).
  `tests/test_eval_fixtures.py` checks that each current pair agrees, replays the Plan stage to
  check that the resume-build fixtures (with its `HANDOFF.md`) are what the Plan stage
  writes now, and runs `resume` on the resume-build and old-version fixtures (and `next`
  on resume-build). A release that raises `SCHEMA` adds an `old-version-<x>x`
  fixture from the last release's resume-build state. When the state or the handoff changes, regenerate the resume-build
  fixtures with `AUTODEV_WRITE_FIXTURES=1 python3 -m unittest
  tests.test_eval_fixtures`, never by hand.
- **Briefs and results.** Each `{{slot}}` in an agent file or an instructions
  part is listed as AUTO, CALLER or OPTIONAL in
  `skills/auto-dev/scripts/lib/briefs.py` (a part's own slot, in `PARTS` in
  `lib/instructions.py`), and each agent
  file's `auto-dev-result` block lists exactly the `next` tokens `RESULTS` gives
  it there; `MODE_RESULTS` narrows them per mode, as the agent file's prose
  says. `tools/check-repo.py` checks the slots and `RESULTS`, and that every
  template a script parses or an agent names exists.
- **The spawn budget.** A default-lane happy path (standard risk, every
  worker ok the first time) takes at most 5 worker spawns to the first push
  and 7 to ready-for-review; today 3 and 4: the planner (which reviews its own
  draft in the same job), the acceptance tester and the coder (which verifies
  its own work in the same job), then the reviewer. A plan revision the user
  asks for at the post-plan gate adds the revision (4 and 5). `LeanTest` in
  `tests/test_next.py` walks both paths and pins the counts. A high-risk
  happy path takes the same spawns (one reviewer, at a deeper effort), and
  `ShipTest` pins it too. A PR that adds a
  spawn to that path raises the numbers in the test on purpose, says so in its
  Summary, and updates the README's *Size check*; never add a step to the
  happy path without it.

## Branches, commits and PRs

Earlier PRs in this repo predate these rules, so don't copy their style; follow
this section. CI (`.github/workflows/pr-conventions.yml`) checks the branch name
and PR title. Run the same check locally before opening a PR:

```
python3 tools/check-pr.py --branch "$(git branch --show-current)" --title "<PR title>"
```

**Types.** One list is used for both branch names and PR titles:

| Type       | For                                                   | Version bump |
| ---------- | ----------------------------------------------------- | ------------ |
| `feat`     | new pipeline behavior, worker, artifact, script, key  | minor        |
| `fix`      | a bug in a script or a wrong or contradictory rule    | patch        |
| `docs`     | README, CLAUDE.md, or wording that changes no behavior | none        |
| `refactor` | restructuring that changes no behavior                | none         |
| `test`     | tests or evals only                                   | none         |
| `chore`    | metadata, housekeeping                                | none         |
| `ci`       | workflows, lint config, `tools/`                      | none         |

A breaking change (a run in flight can't resume on the new version, or a
`.auto-dev.yml` key or artifact is removed or renamed) adds `!` and is a major
bump.

**Branches: `<type>/<short-kebab-description>`.** Lowercase, words joined by
single hyphens, no ticket numbers or dates: `fix/mutate-mtime`,
`feat/acceptance-tester`, `docs/readme-refresh`. Always branch from an
up-to-date `main`, and never commit to `main` directly. The one exception:
Claude Code cloud sessions are assigned a `claude/…` branch and can't choose
another, so the check accepts `claude/<anything>`; the PR title must still
follow the rules.

**PR titles: `<type>: <summary>`.** `<type>!: <summary>` for a breaking
change. The summary is imperative, lowercase after the colon, no trailing
period, 72 characters at most in total: `fix: give each mutant its own mtime`.
A PR that releases a version names it: `feat: verify builds by running
held-out checks (3.4.0)`.

**Always squash merge.** Every PR lands on `main` as exactly one commit whose
subject is the PR title, so the title is what the history shows. Never use a
merge commit or rebase merge, and never merge with `--admin`. With `gh`:
`gh pr merge <n> --squash --delete-branch`. Edit the squash message so its
body is the PR's Summary, not a list of the branch's commits.

**One topic per PR.** Unrelated fixes go in separate PRs, even small ones,
because a squash merge can't be partly reverted.

**A fresh agent reviews before the PR opens.** After a change that touches
several files, start a new agent, one that didn't make the edits, and have it
review the branch's diff against this file before you open the PR. The author
reads its own change the way it meant to write it; a fresh reader catches what
the author's own tests missed. Fix what it finds in new commits, and say in
the PR's *Testing* section that the review ran.

**PR bodies** follow `.github/pull_request_template.md`: *Summary* (what and
why), *Testing* (what you ran and saw, before and after for a fix, and what was
not tested), *Docs*, and *Not included* when something is left for later.
Leave out Claude Code session info, such as a `https://claude.ai/code/session_…`
link, in the PR body and in the squash message built from its Summary.

**Commits on the branch** are squashed away, so they only need to make sense
during review: a short imperative subject, one logical change each. Fix review
findings in new commits; don't force-push over a branch someone is reviewing.
Bring in `main` by merging it, not rebasing, once a review has started.

**Versioning.** The version in `.claude-plugin/plugin.json` follows the bump in
the types table, in the same PR. A minor or major bump also adds an
*Upgrading from X.Y* section to `UPGRADING.md`.

The one exception is a PR into a release branch (`feat/release-<x>-<y>-<z>`,
which gathers several PRs into one release): it doesn't bump `plugin.json` or
edit `UPGRADING.md`. The release branch carries the version, and its upgrade
notes are written once, in the release PR, so parallel PRs don't collide in
`UPGRADING.md`. When the change needs an upgrade note, the PR's Summary carries
its text on an `Upgrade note:` line, for the release PR to collect. The release
PR itself, into `main` and naming the version in its title, bumps the version
and writes the *Upgrading from X.Y* section as above.

## Writing style

Plain, direct sentences. Say what the pipeline does, and why when it isn't
obvious. Reference files by their repo path (`skills/auto-dev/references/…`)
in the README, and by `references/…` inside `SKILL.md`.

No paths from your own machine. Users keep their files wherever they like, so a
command or example in the docs must not assume a home-folder layout, such as
your home directory's absolute path or a folder of your own under `~`. Write
this repo's clone as `/path/to/auto-dev` and say once nearby what to replace it
with. Paths a tool fixes, such as `~/.claude/agents` or `~/.config/auto-dev`,
are fine. `tools/check-repo.py` flags the rest.
