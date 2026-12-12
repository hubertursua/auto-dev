# auto-dev

A Claude Code plugin that carries one coding task, from a ticket, an idea or a
spec, to a reviewed pull request with CI green, and a setup skill that gets a
repo ready for it.

You stay in charge of two decisions: the plan and the merge. auto-dev writes
its plan, shows you a short brief of it, and waits for your approval before it
changes any code. Then it builds the change with tests, opens a draft PR,
reviews it, gets CI green, and hands it over. It never merges.

It works in any stack: it reads the repo's own guidance and CI to learn how the
repo checks its work. Jira and other trackers are optional; it reads a ticket
with whatever tool you have connected, or asks you to paste it.

Upgrading from an earlier version? See [`UPGRADING.md`](UPGRADING.md).

## Why it is a page of instructions

Until 6.0, auto-dev ran a fixed team of worker agents, driven step by step by
a state machine. The benchmark in `bench/` measured what that structure
bought, against plain Claude Code on the same tasks:

- **6.0 cost about 13 times as much** and took about 11 times as long, for the
  same hidden-test results.
- **A one-page set of instructions matched plain Claude Code's accuracy on
  every set it ran** (easy, temptation, hard, unclear intent, real issues),
  including the tasks plain Claude Code gets wrong, and brought the behavior
  that matters: it agreed the plan first, stayed in scope, reported the traps
  it found in the PR, and ran the repo's full checks.
- **A completion checker** that re-checked each run's work and reviewed its
  diff added cost and found nothing the instructions had missed.

So auto-dev is now that page, refined where the measurements pointed. 7.0.0
passed every hidden test the instructions page passed, and more on one real
issue, at 1.3 to 2.5 times its cost per task. The numbers and how to reproduce them are in
`bench/README.md` and `bench/results/`.

## Install

Add this repo as a marketplace, then install the plugin. From GitHub:

```
/plugin marketplace add hubertursua/auto-dev
/plugin install auto-dev@auto-dev-marketplace
```

Or from a local clone, point at the directory that contains `.claude-plugin/`:

```
/plugin marketplace add ./auto-dev
/plugin install auto-dev@auto-dev-marketplace
```

Without the plugin system, link the skills into your user folder instead
(replace `/path/to/auto-dev` with where you cloned this repo):

```
ln -s /path/to/auto-dev/skills/auto-dev ~/.claude/skills/auto-dev
ln -s /path/to/auto-dev/skills/setup ~/.claude/skills/auto-dev-setup
```

Linked this way, the skills aren't namespaced under `auto-dev:`; ask for
setup in words ("auto-dev setup, audit this repo"), which its description
matches.

auto-dev needs `git`, and `gh` signed in to open and watch pull requests. It
runs no scripts of its own.

**Model.** The session writes the code itself, so run it on Opus. auto-dev
never asks you to switch.

## Using it

Ask for it in plain words: "auto-dev this: …", "pick up JIRA-1234 and ship
it", "take it all the way to a PR". A run goes through six steps
(`skills/auto-dev/SKILL.md` holds them in full):

1. **Understand the task:** the ticket, the code it touches and every caller
   of what will change, and how the repo checks its work (the commands in its
   CLAUDE.md and its CI configuration).
2. **Agree the plan.** auto-dev writes the plan for itself in
   `.auto-dev/PLAN.md` and a brief for you in `.auto-dev/BRIEF.md`, then shows
   you the brief and waits. The brief is a short document with four parts, each
   item labeled so you can answer by label ("B1: no"): A, what it understood
   you want; B, the decisions you might disagree with, a second reasonable
   reading of the request among them, or something left as it is that you'd
   expect to change; C, what will change and what you'd expect to stay as it
   is; D, what could break.
   When the code or docs contradict the literal request, it recommends the
   reading that resolves the contradiction, as item A1.
   To skip this stop, say so in the request or in your repo's CLAUDE.md.
3. **Build it** on a new branch, with a test for each behavior in the plan,
   staying in scope: a bug found outside the task goes in the PR's
   *Follow-ups*, not its diff. The repo's checks pass before anything is
   pushed.
4. **Open a draft PR and get CI green,** fixing the failures the change
   caused.
5. **Review it,** PR or not, with Claude Code's `/code-review`, and
   `/security-review` when the change touches input, authentication, secrets
   or data access. Findings it agrees with get fixed; the rest are listed for
   you with the reason.
6. **Hand it over:** a summary, the open review findings and the follow-ups,
   and a question: mark it ready for review? It stays a draft while CI is red.
   You merge.

**Picking up later.** Start a new session and say "auto-dev continue". It
reads `.auto-dev/`, the branch and the PR, and carries on from the first step
that isn't finished. Ask it to handle the PR's review comments and it reads
them with `gh` and answers or fixes each.

**The `.auto-dev/` folder** holds only the plan and the brief. auto-dev keeps
it out of commits with a `.gitignore` inside the folder that ignores
everything in it, itself included, so it never touches your repo's ignore
files or `.git/`. If a formatter or linter in your checks walks the whole tree
without reading that file, add `.auto-dev/` to that tool's ignore file; a run
leaves the repo's ignore files alone.

## Making a repo safe for an agent

The things that must never happen, whatever the model does, are enforced
better by Claude Code's and GitHub's own settings than by instructions. They
then apply to every session and every person, not only to auto-dev runs.

Run `/auto-dev:setup` in the repo once, and again when its CI or tooling
changes. It audits the repo, reports what's missing with a label on each
item, and sets up what you agree to: it shows each file change before making
it, and asks whether the Claude Code rules go in the repo's settings or your
own. It only proposes the GitHub ruleset, with the command to create it,
because that affects everyone on the repo and needs admin rights. The skill's
page is `skills/setup/SKILL.md`. What it sets up:

- **In `.claude/settings.json`** (the repo's, shared with the team, or your
  own `~/.claude/settings.json`), deny merging and force pushes:

  ```json
  {
    "permissions": {
      "deny": [
        "Bash(gh pr merge:*)",
        "Bash(gh api *merge*)",
        "Bash(git push --force:*)",
        "Bash(git push -f:*)",
        "Bash(git push --force-with-lease:*)"
      ]
    }
  }
  ```

  These match on how a command is written, so a force push written another
  way (`git push origin +main`) slips past them: they are a first line, and the
  GitHub rules below are the guarantee. Allowing the repo's check commands and
  read-only `gh` there as well saves the run from stopping on permission
  prompts.
- **On GitHub,** a branch protection rule or ruleset on the default branch
  that requires the CI checks and a review, and blocks force pushes. With
  required checks, a PR with red CI can't be merged even if it was marked
  ready too early.
- **In the repo's CLAUDE.md,** the commands that install, lint, type-check,
  format and test, as CI runs them. Every session reads them there.
- **In `.gitignore` and the formatter's ignore file,** `.auto-dev/`, so tools
  that walk the whole tree leave a run's plan and brief alone.
- **From auto-dev 6.x,** the commands in an `.auto-dev.yml` or a saved profile
  move into CLAUDE.md.

## The benchmark

`bench/` holds the benchmark that shaped this design: a headless driver, task
sets with hidden tests (easy, temptation, hard, unclear-intent, long, and real
issues from an open-source repo), a grader, and the results of every arm run
so far. Any later version of auto-dev can be run the same way and compared
with them; `bench/README.md` says how.

## Repository layout

```
.claude-plugin/         plugin.json (name, version) and marketplace.json
skills/auto-dev/
  SKILL.md              the instructions page a run follows
skills/setup/
  SKILL.md              the setup skill: audits a repo, sets up what's missing
bench/                  the benchmark (bench/README.md); not part of the plugin
tests/                  unit tests for tools/ and bench/
  fake_gh/              a fake `gh` that plays back scripted responses
tools/check-repo.py     checks that the repo's files agree with each other
tools/check-pr.py       checks a branch name and PR title against the conventions
tools/check-identity.py checks that no file names the person committing (run by the pre-commit hook)
tools/run-tests.py      runs the test suite with its test classes in parallel
tools/eval-run.py       gives each benchmark eval its own branches of the fixture repo, and cleans them up
ruff.toml               lint config
.github/                CI workflows (checks, PR conventions) and the PR template
.githooks/              the pre-commit hook (turn on with `git config core.hooksPath .githooks`)
CLAUDE.md               conventions for agents (and people) changing this repo
UPGRADING.md            what changed in each release
```

## Contributing

Before pushing, run the same checks CI runs:

```
ruff check .
python3 tools/check-repo.py
python3 tools/run-tests.py
```

Before opening a PR, check its branch name and title with `python3
tools/check-pr.py --branch <branch> --title "<PR title>"`; CI runs the same
check.

Turn on the pre-commit hook once per clone with `git config core.hooksPath
.githooks`. It runs `tools/check-identity.py`, which stops a commit when a
staged file names you: your git name or email, the email's local part, your
login name or your GitHub username. The repo's `<owner>/<repo>` slug and the
author and owner names in `.claude-plugin/*.json` may name you.

Branch and PR conventions, the language-agnostic rules and how a change is
measured with the benchmark are in [`CLAUDE.md`](CLAUDE.md).
