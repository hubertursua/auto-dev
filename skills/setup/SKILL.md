---
name: setup
description: >-
  Audits a repository for working with an agent such as auto-dev, reports what
  is missing, and sets up what the user agrees to: the repo's check commands
  in CLAUDE.md, Claude Code permission rules that deny merging and force
  pushes and allow the checks, CI on pull requests, a GitHub ruleset on the
  default branch, and keeping auto-dev's scratch folder out of the repo's
  tools. Use when the user asks to set up or audit a repo for auto-dev or for
  agents ("auto-dev setup", "is this repo ready for auto-dev", "make this repo
  safe for an agent"), or after upgrading from auto-dev 6.x to move
  `.auto-dev.yml` commands into CLAUDE.md. Not for carrying out a task: that
  is auto-dev itself.
---

# auto-dev setup

Leave the repo ready for an agent to take a task to a pull request, with the
few things that must never happen (a merge without the user, a force push, a
red PR merging) blocked by Claude Code's and GitHub's own settings rather than
by instructions, which a model can miss. Audit first and change nothing; then
report; then set up only what the user agrees to. You never change GitHub's
settings yourself: they affect everyone on the repo and need admin rights.

## 1. Audit

For each area, find out whether it holds, and if not, what is missing.

- **CI:** the repo's CI configuration. Does it run on pull requests, and which
  checks (job names) does it run?
- **Checks in CLAUDE.md:** does the repo's CLAUDE.md (or a file it imports)
  say how to install dependencies, lint, type-check, check formatting and run
  the tests, the way CI runs them? Compare it with the CI configuration, the
  package manifest's scripts, any task runner and CONTRIBUTING. Every session
  reads CLAUDE.md, so that is where the commands belong.
- **Claude Code settings:** the repo's `.claude/settings.json` and
  `.claude/settings.local.json`, and the user's `~/.claude/settings.json`. Is
  there a deny rule for merging and for each form of force push? Allow rules
  for the check commands and read-only `git` and `gh`, so a run doesn't stop
  on a permission prompt for each of them?
- **GitHub,** read-only through `gh`: the default branch's rulesets (`gh api
  repos/<owner>/<repo>/rules/branches/<branch>`) and classic protection (`gh
  api repos/<owner>/<repo>/branches/<branch>/protection`). Do they block force
  pushes and require pull requests, a review, and the status checks CI runs,
  by their job names? A 404 means none; a 403 means you can't see them, so say
  that rather than guessing.
- **`.auto-dev/`:** a run keeps its own scratch folder out of git, but a
  formatter or linter that walks the tree without reading nested ignore files
  will flag the files in it. Is `.auto-dev/` in the root `.gitignore` and in
  each such tool's ignore file?
- **auto-dev 6.x leftovers:** an `.auto-dev.yml`, or a saved profile for this
  repo under `~/.config/auto-dev/profiles/`. 7.0 ignores both; their commands can move
  into CLAUDE.md.

## 2. Report

Write the report as a document the user can answer by label: a heading per
area and short labeled items (A1, A2, B1…). For each gap, say what is
missing, why it matters in a sentence, and what you propose. Give each area
that already holds one line saying so. End by asking which proposals to
apply, by label, and, if you will touch Claude Code settings, which file the
rules go in:

- the repo's `.claude/settings.json`, committed and shared with the team; or
- the user's own `~/.claude/settings.json`, for them alone, in every repo.
  Rules that name this repo's commands then go in the repo's
  `.claude/settings.local.json`, which isn't committed.

Don't choose for them: the first changes what the whole team's sessions may
do.

## 3. Set up

Before you change a file, show the change as a diff and apply it once the user
confirms. Merge into what is there: keep every existing rule and section.

- **Settings:** add to `permissions.deny` the rules the user agreed to:
  ```json
  "Bash(gh pr merge:*)",
  "Bash(git push --force:*)",
  "Bash(git push -f:*)",
  "Bash(git push --force-with-lease:*)"
  ```
  and to `permissions.allow` each check command as CLAUDE.md writes it, and
  the read-only commands a run uses (such as `Bash(git status:*)`,
  `Bash(git diff:*)`, `Bash(git log:*)`, `Bash(gh pr view:*)`,
  `Bash(gh pr checks:*)`, `Bash(gh run view:*)`). Deny rules match how a
  command starts, so a force push written another way slips past them; say
  so, and that the GitHub ruleset is the guarantee.
- **CLAUDE.md:** a short section with the commands. Run each one first and
  write only commands that work from this checkout; for one that fails on the
  untouched repo, say so instead of writing it.
- **Ignore files:** add `.auto-dev/` where the audit found it missing.
- **GitHub:** propose, don't apply. Give the settings page (*Settings →
  Rules → Rulesets*) and the exact command, with the repo's own check names
  filled in:
  ```
  gh api --method POST repos/<owner>/<repo>/rulesets --input ruleset.json
  ```
  where `ruleset.json` is:
  ```json
  {
    "name": "<default branch>: reviewed, green, no force push",
    "target": "branch",
    "enforcement": "active",
    "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
    "rules": [
      {"type": "non_fast_forward"},
      {"type": "deletion"},
      {"type": "pull_request", "parameters": {
        "required_approving_review_count": 1,
        "dismiss_stale_reviews_on_push": true,
        "require_code_owner_review": false,
        "require_last_push_approval": false,
        "required_review_thread_resolution": false}},
      {"type": "required_status_checks", "parameters": {
        "strict_required_status_checks_policy": false,
        "required_status_checks": [{"context": "<a CI job name>"}]}}
    ]
  }
  ```
  If the user works alone, a required review blocks their own merges. Offer
  to leave the review rule out rather than add them to the bypass list: an
  agent signed in to `gh` as them would bypass it too.

Don't commit. When you're done, list what changed and what is still open
(the GitHub proposal, a check that fails on the untouched repo), and suggest
committing the shared files on a branch with a pull request, since they
change what every session on the repo may do.
