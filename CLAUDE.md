# auto-dev — notes for agents working on this repo

This repo is the auto-dev plugin: two skills, each a page of instructions.
`skills/auto-dev/SKILL.md` is the one a Claude Code session follows to carry a
task to a pull request; `skills/setup/SKILL.md` audits a repo and sets up what
an agent needs there. It ships no scripts and no agents. The rest of the repo
is its tooling: `bench/`, the benchmark that measures each release, `tools/`,
the repo's own checks, and their tests. `README.md` is the user-facing
description, and it is the file most often left stale.

## Before every push

Run all three from the repo root. CI (`.github/workflows/checks.yml`) runs the
same on Python 3.9 and 3.13, and a PR isn't ready until they pass.

```
ruff check .                              # lint (config: ruff.toml)
python3 tools/check-repo.py               # files agree with each other
python3 tools/run-tests.py                # the tests, a process per test class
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

`tools/check-repo.py` catches drift a reviewer would miss: a JSON file that
doesn't parse, `plugin.json` and `marketplace.json` disagreeing, a skill whose
description is over Claude Code's 1024-character limit, a file the README or
this file names that doesn't exist, and a path from one person's machine
(`/Users/<name>`, a folder of your own under `~`). When you add a sync rule
below that a script can check, add it there.

## Changing the skills

`skills/auto-dev/SKILL.md` is the whole method. A session reads all of it on
every run, so every line costs every user. The rules below hold for
`skills/setup/SKILL.md` too.

- **Say why.** A rule the model can't see the reason for gets applied in the
  wrong places. Give the reason in the same sentence, and save emphatic
  "never" and "always" for what truly has no exception (merging, force
  pushes).
- **Describe the goal, not a script.** Say what done looks like and let the
  model choose how. No step-by-step reasoning rituals, no required phrasings.
- **Say each rule once.** A repeated rule drifts.
- **Take no example from the benchmark's tasks.** The page is measured on
  them (`bench/tasks/`), so an example that echoes a task's trap or intent
  hands the run its answer and spoils the measurement.
- **Measure a behavior change.** A change to what a run does is judged with the
  benchmark before it ships (*The benchmark* below). A wording fix that
  changes no behavior isn't.

## The benchmark

`bench/` holds the benchmark: a headless driver that runs one task through a
version of auto-dev (any ref of this repo, `--plugin-ref`, or a folder,
`--plugin-dir`) or through plain Claude Code, the task sets with their hidden
tests, a grader, and the results so far in `bench/results/`. It checks the
finished PR against hidden tests, shortcuts, the behaviors that matter (plan
approval, reported traps, drafts while CI is red) and cost.

A release is judged as a whole against bare Claude Code, the measured
instructions page (`bench/arms/instr/`) and earlier releases: run the groups
`bench/README.md` (*Benchmark a new version*) names at the release's ref, in a
fresh session, and put `bench/compare.py`'s result in the release PR. A
behavior change between releases runs the task sets it touches the same way.
`bench/` is not part of the plugin: `--plugin-ref` leaves it out, and its
tasks run against a TypeScript fixture, so the language-agnostic rules below
are for the skill, not for the task files. Its house rules (one run at a time,
`eval/<run>/` branches only, cleanup only with the owner's OK) are in
`bench/README.md`.

## Changing a tool or the benchmark

- **Standard library only**, Python 3.9+. People run these with whatever
  `python3` they have.
- **Keep the CLI contract.** Each script's docstring is its `--help` and lists
  its exit codes. If you change an exit code or an output line, update the
  docstring and every place that quotes it.
- **Add a test** for every fix or new behavior, in the file for what you
  changed: `tests/test_bench.py` (`bench/`), `tests/test_check_repo.py`,
  `tests/test_check_identity.py`, `tests/test_check_pr.py`,
  `tests/test_run_tests.py` or `tests/test_eval_run.py` (`tools/`), and check
  that it fails without your change. Tests run the script as a subprocess and
  build throwaway git repos in a temp dir. A command that calls `gh` is tested
  against `tests/fake_gh/gh`, which plays back the responses the test scripts;
  never call the real GitHub from a test.
- **Fail safe.** "Could not run" is exit 2, never a pass. Never leave the user's
  tree changed.
- Keep a script executable, with its `#!/usr/bin/env python3` line.

## Keep auto-dev language-agnostic

auto-dev has to work the same in a Python, Node, Go or Elixir repo. A run
learns the repo's stack from the repo itself: its CLAUDE.md, its CI
configuration, its build files. Agents copy what they read, so a rule or
example written for one language becomes a default for every repo.

- **Stack-specific facts stay out of the skill.** Commands, tool names, file
  layouts and test-framework syntax are read from each repo, never written
  into this one. The skill describes a step in neutral terms ("the repo's test
  command", "the framework's skip marker").
- **Examples are in TypeScript, and say so.** An example that names a command,
  path or code uses TypeScript, a language most readers know, and is labeled
  "example in TypeScript". Where no example is needed, use a neutral
  placeholder (`<test command>`, `src/<module>`). No other language is
  allowed.

Before pushing, grep what you changed for one stack's terms
(`grep -rn -i -E "elixir|exunit|mix |credo|dialyzer|\.exs?\b" skills/`, and the
same for any other stack your change mentions). Each hit should be scoped to
that stack or one example among several.

## Every PR keeps README.md current

If a PR changes what a run does, update `README.md` **in the same PR**. Don't
leave it for a follow-up. Before you open or update a PR, compare the diff
against this list and edit each README section it touches:

| If the PR changes…                                  | Update in README.md |
| --------------------------------------------------- | ------------------- |
| a step of the run, the plan or the brief, the review | *Using it* |
| what the settings or GitHub should enforce          | *Making a repo safe for an agent* |
| the benchmark's sets, arms or results               | *The benchmark*, and *Why it is a page of instructions* if the findings change |
| the repo's folders                                  | *Repository layout* |
| install steps, a dependency or the plugin/marketplace name | *Install* |

The README is for someone deciding to use auto-dev or running it: what a run
does and why, not every rule behind it. Keep each section to a summary and
point to `SKILL.md` for the detail, rather than copying it in. What changed in
a release goes in `UPGRADING.md`, not the README.

If you're unsure, check: would someone reading only the README now be wrong
about something? If yes, fix the README.

## Keep these in sync too

- **Version.** Bump `.claude-plugin/plugin.json` as _Branches, commits and
  PRs_ says (a PR into a release branch doesn't: see **Versioning** there). An
  *Upgrading from X.Y* section in `UPGRADING.md` (newest first) says what
  changed and what a user has to do.
- **Descriptions.** `plugin.json` and `marketplace.json` carry the same plugin
  description; `tools/check-repo.py` checks it.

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
| `feat`     | new behavior in the skill                             | minor        |
| `fix`      | a wrong or contradictory rule in the skill            | patch        |
| `docs`     | README, CLAUDE.md, or wording that changes no behavior | none        |
| `refactor` | restructuring that changes no behavior                | none         |
| `test`     | tests or the benchmark (`bench/`) only                | none         |
| `chore`    | metadata, housekeeping                                | none         |
| `ci`       | workflows, lint config, `tools/`                      | none         |

A breaking change (a run in flight can't be picked up on the new version, or
something a user set up stops working) adds `!` and is a major bump.

**Branches: `<type>/<short-kebab-description>`.** Lowercase, words joined by
single hyphens, no ticket numbers or dates: `fix/brief-order`,
`feat/setup-skill`, `docs/readme-refresh`. Always branch from an
up-to-date `main`, and never commit to `main` directly. The one exception:
Claude Code cloud sessions are assigned a `claude/…` branch and can't choose
another, so the check accepts `claude/<anything>`; the PR title must still
follow the rules.

**PR titles: `<type>: <summary>`.** `<type>!: <summary>` for a breaking
change. The summary is imperative, lowercase after the colon, no trailing
period, 72 characters at most in total: `fix: put the brief's riskiest
decision first`. A PR that releases a version names it: `feat: keep the
plan brief's labels across sessions (7.1.0)`.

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

Plain, direct sentences. Say what a run does, and why when it isn't obvious.
Reference files by their repo path (`bench/README.md`) in the README and this
file.

No paths from your own machine. Users keep their files wherever they like, so a
command or example in the docs must not assume a home-folder layout, such as
your home directory's absolute path or a folder of your own under `~`. Write
this repo's clone as `/path/to/auto-dev` and say once nearby what to replace it
with. Paths a tool fixes, such as `~/.claude/settings.json` or `~/.claude/skills`,
are fine. `tools/check-repo.py` flags the rest.
