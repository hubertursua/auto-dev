---
name: setup
description: >-
  Audits a repository for working with an agent such as auto-dev, reports what
  is missing, and sets up what the user agrees to: the repo's check commands
  in CLAUDE.md, Claude Code permission rules that deny merging and force
  pushes and allow the checks, and keeping auto-dev's scratch folder out of
  the repo's tools. It checks that CI runs on pull requests, and proposes a
  GitHub ruleset for the default branch without creating it. Use when the user asks to set up or audit a repo for auto-dev or for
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

- **CI:** does the repo's CI run on pull requests, and which checks does it
  report? Read the names from a recent PR (`gh pr checks <number>`), as
  GitHub shows them, not from the config: a job's `name:` with any matrix
  values filled in, or its id when it has no name.
- **Checks in CLAUDE.md:** does the repo's CLAUDE.md (or a file it imports)
  say how to install dependencies, lint, type-check, check formatting and run
  the tests, the way CI runs them? Compare it with the CI configuration, the
  package manifest's scripts, any task runner and CONTRIBUTING. Every session
  reads CLAUDE.md, so that is where the commands belong.
- **Claude Code settings:** the repo's `.claude/settings.json` and
  `.claude/settings.local.json`, and the user's `~/.claude/settings.json`. Is
  merging denied, and each form of force push? Are the check commands and the
  read-only `gh` commands a run uses allowed, so it doesn't stop to ask?
- **GitHub,** read-only through `gh`: the default branch's rulesets (`gh api
  repos/<owner>/<repo>/rules/branches/<branch>`; an empty list means none) and
  classic protection (`.../branches/<branch>/protection`; a 404 saying "Branch
  not protected" means none). Any other 404 or 403 means you can't read it
  (it needs admin rights): say so rather than guess. A private repo on
  GitHub's free plan can't protect branches: check, and say so.
- **`.auto-dev/`:** a run keeps its scratch folder out of git, but a formatter
  or linter that walks the tree without reading nested ignore files will flag
  the files in it. Is `.auto-dev/` in the root `.gitignore` and in each such
  tool's ignore file?
- **auto-dev 6.x leftovers:** an `.auto-dev.yml`, or a saved profile for this
  repo (under `$AUTO_DEV_PROFILES_DIR`, `$XDG_CONFIG_HOME/auto-dev/profiles/`
  or `~/.config/auto-dev/profiles/`). 7.0 ignores both.

## 2. Report

Write the report as a document the user can answer by label: a heading per
area and short labeled items (A1, A2, B1…). For each gap, say what is
missing, why it matters in a sentence, and what you propose; give an area
that holds one line. Ask which proposals to apply, by label, and, if you will
touch Claude Code settings, where the rules go: the repo's
`.claude/settings.json`, committed and shared with the team, or the user's
own `~/.claude/settings.json`, for them alone in every repo, with the rules
that name this repo's commands in the repo's `.claude/settings.local.json`.
Don't choose for them: the first changes what the whole team's sessions may
do.

## 3. Set up

Show each file change as a diff and apply it once the user confirms. Merge
into what is there: keep every existing rule and section.

- **Settings:** add to `permissions.deny` what the user agreed to:
  ```json
  "Bash(gh pr merge:*)", "Bash(gh api *merge*)",
  "Bash(git push --force:*)", "Bash(git push -f:*)",
  "Bash(git push --force-with-lease:*)"
  ```
  and to `permissions.allow` each check command as CLAUDE.md writes it, and
  `gh pr view`, `gh pr checks` and `gh run view` (read-only `git` needs no
  rule). Deny rules match how a command is written, so `git push origin
  +<branch>` or `git push origin <branch> --force` slips past them: say so,
  and that the GitHub ruleset is the guarantee. If the rules go in
  `.claude/settings.local.json`, check that git ignores it (`git check-ignore
  -q .claude/settings.local.json`) and, if not, add it to `.gitignore` in the
  same change.
- **CLAUDE.md:** a short section with the commands, from CI, the manifest, or
  an `.auto-dev.yml` or 6.x profile the audit found. Run each first, in the
  form CI runs (a frozen or locked install), and write only those that work
  from this checkout; afterwards check `git status` and restore anything they
  changed.
- **Ignore files:** add `.auto-dev/` where the audit found it missing.
- **GitHub:** propose, don't apply. Give the settings page (*Settings → Rules
  → Rulesets*) and the command, `gh api --method POST
  repos/<owner>/<repo>/rulesets --input ruleset.json`, with this file and the
  check names from the audit (only checks that run on every pull request: a
  required check that never reports blocks every merge):
  ```json
  {
    "name": "default branch: reviewed, green, no force push",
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
        "required_status_checks": [{"context": "<check name>"}]}}
    ]
  }
  ```
  GitHub won't let a PR's author approve it, and the agent opens PRs as the
  user's `gh` login, so a user who works alone can't meet a required review.
  For them, propose `"required_approving_review_count": 0`: keep the rule,
  which still requires a pull request, and say that the merge is then guarded
  only by the deny rules above. Don't propose a bypass list: an agent signed
  in as the user would bypass it too.

Don't commit. List what changed and what is still open (the GitHub proposal,
a check that fails on the untouched repo), and suggest committing the shared
files on a branch with a pull request, since they change what every session
on the repo may do.
