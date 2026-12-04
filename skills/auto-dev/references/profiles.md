# Stack profiles — research, confirmation, saving, and overrides

A **stack profile** tells the pipeline how a repo installs its dependencies and
which quality-gate commands constitute "done."

auto-dev ships **no** stack profile. Each repo gets its own: the first run
researches it (the `auto-dev:profiler` worker), the user confirms it, and the
user may save it on their machine, outside every checkout, where later runs from
any clone or worktree of the same repo find it.

## Contents

- **Profile schema** — the keys a profile holds and what each means.
- **Testing the profile before the plan** — the gate run once on the
  untouched code, and what happens to a check red there.
- **Saved profiles** — where they live and how a run finds them.
- **Permissions** — what the user allows so a run saves the profile and runs
  without prompts, and the guidance to show them.
- **Monorepos, umbrellas, and multi-stack repos** — scoping the quality gate to
  the right package.
- **Repo-local override — `.auto-dev.yml`** — every key a project can override.

`autodev.py next --repo` finds, researches and confirms the profile
(`references/plan.md`, step 2): it runs `profile-path.py` and
`validate-config.py` itself, asks a lookup whether a saved profile's gate tools
are adopted and, when one is not, asks the user the gate-check question (keep the
checks, leave them out of this run, or stop) before the run exists (when the
repo's `.auto-dev.yml` sets `gate`, its gate replaces the saved one: no lookup,
no question), spawns the profiler when there is no usable profile, asks the user the profile question and
writes the saved file on their `save` answer. A saved profile is never edited to
leave a check out: the run gets its own copy without it. `autodev.py
init`, which it runs, then validates the profile, applies `.auto-dev.yml` over it,
refuses a quality gate with no test command, and writes `.auto-dev/profile.md`.

## Profile schema

A profile is plain YAML: a subset of the `.auto-dev.yml` keys, the ones that
describe how the stack installs and checks itself. Repo policy (branches, budget,
gates, Jira) stays in `.auto-dev.yml` and never goes into a saved profile;
`validate-config.py --profile` refuses it. **Commands are run verbatim** — never
paraphrase or "improve" a command string; if a command is wrong, fix the profile
or the override, not the invocation.

Example in TypeScript:

```yaml
stack: typescript             # the stack's name, recorded in profile.md
# Dependency install / toolchain activation, run once in Phase 1 after worktree
# creation. Run in order; stop on first failure and report.
setup:
  - "npm ci"
# The quality gate: the ordered checks that must all be green before the push (Phase 5).
# Each check maps to a lint/<report>.md artifact.
# kind is advisory (compile|format|lint|typecheck|test|build); `command` is
# what actually runs; `report` is the .auto-dev/lint/ filename; optional
# `files` is the check scoped to some files, with <files> where they go;
# optional `tests` is the check scoped to some tests, with <tests> (a list of
# test IDs) or <test> (one), and `tests_example` is one ID in the runner's syntax.
gate:
  - { kind: typecheck, command: "npx tsc --noEmit",       report: "TYPECHECK.md" }
  - { kind: lint,      command: "npx eslint .",           report: "LINT.md",
      files: "npx eslint <files>" }
  - { kind: format,    command: "npx prettier --check .", report: "FORMAT.md",
      files: "npx prettier --check <files>" }
  - { kind: test,      command: "npm test",               report: "TEST.md",
      files: "npx vitest run --reporter=verbose <files>",
      tests: "npx vitest run --reporter=verbose <tests>",
      tests_example: "src/todos/delete.test.ts:14" }
# Optional: gitignored files copied from the main checkout into the run's worktree
# before `setup` runs — env/config a suite needs but git does not track.
worktree_files: [".env", ".env.test"]
# Optional: how tests are scoped (services required, monorepo layout, slow tiers)
test_notes: "…"
# Optional: a code-index tool for finding a symbol's definition and callers.
# <symbol> is replaced by the name looked up. Omit it to use `grep -n`.
symbol_lookup:
  definition: "<index-tool> definition <symbol>"
  references: "<index-tool> references <symbol>"
# Optional: the property-based testing library the repo already depends on.
# Omit it when the repo has none: auto-dev never installs one.
property_testing: "<library>"
# Optional: how to run the repo's app, for the coder's running-system pass.
# Each command is the repo's own; <args> is where the coder's arguments go.
run_recipe:
  seed: ["npm run build"]                 # before the start
  start: "npm run dev"
  ready: "<http-client> --fail http://localhost:3000/health"   # exits 0 once it answers
  sign_in: ["npm run dev:sign-in"]        # once it is ready
  exercise:
    address: "http://localhost:3000"
    request: "<http-client> <args>"
    cli: "node dist/cli.js <args>"
    browser: "<browser-tool> <args>"
# Optional: globs of files that hold sensitive code under paths that don't say so.
# The risk re-check after the build treats a changed file matching one as sensitive.
sensitive_paths: ["src/middleware.ts", "src/users/**"]
# Optional: the CI provider Phase 6 watches (github-actions|circleci|gitlab|none).
ci: github-actions
# Optional: how this repo writes a commit and a PR (each omitted: auto-dev's default).
commit_format: "<area>: <summary>, lowercase and imperative, e.g. todos: sort by due date"
pr_title_format: "<summary> (<ticket>), e.g. Sort todos by due date (TODO-7)"
pr_body:
  template: ".github/PULL_REQUEST_TEMPLATE/feature.md"  # when not the default template
  evidence_heading: "How was this tested?"   # the heading the evidence block goes under
  sections: ["What", "Why"]                  # no template: the recent merged PRs' headings
pr_guidance: ["CONTRIBUTING.md", "<claude-dir>/skills/pr/SKILL.md"]
```

Fields:

- **`stack`** (optional) — a short name for the stack, recorded in `profile.md`.
  It selects nothing.
- **`setup`** (required) — ordered install/activation commands; may be `[]`.
- **`gate`** (required) — the ordered quality-gate checks. Each is
  `{ kind, command, report }`, and one must be `kind: test`. The pipeline is
  only "green" when every `command` exits clean. A check may add `files`: the
  same check run on only some files, with `<files>` where the paths go (`run`
  fills in each path relative to the worktree, quoted). Write `<files>`
  unquoted, as a word of its own, with no `$` before it:
  `run` quotes each path itself, so the form's own quotes would let the shell
  expand a file named `$(…)`, and both `validate-config.py` and `run` refuse a
  quoted one. Workers run a check through `autodev.py run gate
  <n>`, which runs `command` in the worktree, or `files` with `--files <path>
  …`. The quality gate runs each non-test check whole this way. When CI is
  watched and the gate has one `kind: test` check, it runs that check only on
  the change's tests (its `files` form, on the test files the branch changed
  and the acceptance check files), and leaves it to CI, naming it in its
  summary, when it has no `files` form or the change has no test file: with
  one test check, CI is the one full run of the test suite. When the gate has
  two or more test checks, or CI isn't watched, the quality gate runs every
  check whole, test checks too. The coder runs any test check at any scope,
  as often as it needs: its brief gives each gate check's whole line and a
  test check's scoped lines.
  `run test` runs the test check scoped, with `--files` or `--tests` (below);
  run with neither it runs whole. When the gate has several test checks,
  `run test`, the coder's acceptance run and its mutation run use the first
  one with a `files` form (else the first test check), so give that form to the
  check that runs the test files. The test check's `files` form must name
  every test it runs and its result, since a base run and the coder's
  acceptance run read the names. Without a `files` form a check only runs
  whole: a worker that wanted it scoped runs it whole and reads the lines
  about its files.

  A check may also add `tests`, its test-ID form: the same check run on only
  some tests, with `<tests>` where a list of test IDs goes (each quoted as
  one argument, for a runner that takes IDs such as `file:line` or a dotted
  test path) or `<test>` where exactly one goes (for a runner whose only
  selector is a single-value filter flag, such as a name or pattern), never
  both. Write the placeholder unquoted, as a word of its own (`--grep=<test>`
  is fine, `"<test>"` is not): `run` quotes each ID itself, so quotes around
  it would reach the runner, and both `validate-config.py` and `run` refuse a
  quoted one. Each form takes only its own placeholder: the `tests` form no
  `<files>`, the `files` form no `<tests>` or `<test>`, since `run` would leave
  the other one in the command for the shell to read as redirects; both
  `validate-config.py` and `run` refuse it. `tests_example` is one ID in the runner's syntax, shown to workers
  beside the form; it needs `tests`. Put `tests` on the same check as the
  `files` form `run test` uses. `run gate <n> --tests <id> …` and `run test
  --tests <id> …` run the test-ID form; an ID that is empty, starts with `-`
  or holds a control character (or, on Windows, ends in a backslash or holds
  `"`, `%` or `!`, also once fullwidth lookalikes are mapped to ASCII) is
  refused, a repeated `--tests` adds its IDs, and a `<test>` form given a
  second ID is refused rather than run on one. When the check has no `tests`
  form, `--tests` falls back to the `files` form on the `--files` paths given
  with it, else to the whole check. Every run prints a `scope:` line
  (`tests`, `files` or `whole`, and why it fell back). Workers' briefs carry
  the filled-in scoped `run` lines and the whole one, with the example ID.

  Words after `--` (`run test --files <path> -- <arg> …`) are extra
  arguments, such as a test-name filter or a `<path>:<line>` target: each is
  quoted as one argument and added where the command (or the `files` or
  `tests` form that runs) has `<args>`, else at its end; with none, `<args>`
  is removed. Put `<args>` in a command whose arguments must go somewhere
  other than its end (example in TypeScript: `npm test -- <args>`). Write
  `<args>` unquoted, as a word of its own, with no `$` before it, as for
  `<files>`: `run` quotes each argument itself, so the profile's own quotes
  would let the shell expand an argument `$(…)`, and both
  `validate-config.py` and `run` refuse a quoted one, in `command` and in
  each form.
- **`worktree_files`** (optional) — gitignored paths seeded into the run's worktree
  before `setup` (in a worktree the user made, a copy already there is kept). A fresh worktree has no `.env`, and the resulting failure looks
  like broken code rather than missing config.
- **`test_notes`** (optional) — hints passed into the coder's and the other workers' briefs so
  tests run at the right scope.
- **`symbol_lookup`** (optional) — commands the `lookup` worker uses instead
  of grep to find where a module, function or class is defined (`definition`) and
  used (`references`). Each must contain `<symbol>`. Phase 1 keeps them only if
  the tool is on PATH; otherwise, or when the profile has none, `profile.md`
  records `grep -n`. A code index answers with less noise than grep, which
  keeps the worker's answers short.
- **`property_testing`** (optional) — the name of the property-based testing
  library the repo already depends on (one that generates many inputs and
  checks that a stated property holds for each), as its manifest writes it.
  The profiler sets it only when a manifest or lockfile lists the library;
  auto-dev never installs one. `profile.md` records it on its Property
  testing line, and the acceptance tester's brief carries it: for a condition
  that states an invariant (something that must hold for every input of a
  kind), the tester may then add one property-based check, beside the
  condition's Example and Edge checks and under the same rules
  (`agents/acceptance-tester.md`). Without the key the line reads `none`, the
  tester writes example-based checks only, and `check-manifest` reports a
  `Property` row as a gap. `property_testing: none` (any case) means no
  library too: it is how a repo's `.auto-dev.yml` turns off the one its saved
  profile names. The value is one line and holds no backtick.
- **`run_recipe`** (optional) — how to run the repo's app, so the coder
  can use the built thing the way a user or caller does when it verifies
  its work (`agents/coder.md`, _Verify your work_, step 9, whose pass is in
  `templates/instructions/coder/running-system.md`). Absent by default, and auto-dev ships no
  value for any key: the profiler takes each command from the repo's own
  files, and you confirm it with the rest of the profile. Its keys:
  - `seed` — commands run in order before the app starts (build what `start`
    runs, load data).
  - `start` — the command that starts the app, in the worktree. It gets a
    process group of its own, which is what gets stopped. Leave it out for
    an app that is only its built command line.
  - `ready` — a command that exits 0 once the app answers; required with
    `start`. It is run before the start, where it must fail (when it passes,
    something else answers there, a port in use say, and nothing is
    started), then until it passes, for `ready_timeout` seconds (default
    120, at most 900), and once more after the stop, where it must fail
    again.
  - `stop` — a command that stops the app. Needed only when `start` leaves
    the app outside its own process group (it returns and the app runs on in
    the background); otherwise the script stops the group with SIGTERM, then
    SIGKILL after 10 seconds.
  - `sign_in` — commands run in order once the app is ready, for what a
    caller needs to be signed in. They keep what they produce in the folder
    `$AUTO_DEV_RUN_DIR` (`.auto-dev/tmp/app/`), where the exercise commands
    read it. Never put a secret in a profile.
  - `exercise` — how the app is used, at least one of `request` (a command
    that sends it a request), `cli` (its built command line) and `browser`
    (a browser-automation tool's command; the profile names whichever tool
    the profiler found on the machine or among the repo's dependencies), plus
    `address`, where the app answers. Each command takes the coder's
    arguments where it has `<args>` (else at its end), each quoted as one
    word; write `<args>` unquoted, as for a gate command. What an exercise
    command runs is published: each command line as run, and the last lines
    of its output, go into the PR description for the condition it was run
    for. So a credential never goes in an exercise command or its arguments:
    the `sign_in` step leaves what later commands need in `$AUTO_DEV_RUN_DIR`
    (a session file, a cookie jar), or the environment holds it. The
    description replaces what looks like a credential with `<redacted>` (an
    `Authorization`, `Cookie`, `Set-Cookie` or API-key header, `Bearer
    <value>`, `user:password@` in a URL, a JWT-shaped string, a `token=` or
    `password=` value, a signed URL's signature, a private key), which is a
    net under this rule, not a guarantee and not a reason to rely on it: it
    knows common forms only. (The description's other output blocks, from
    tests and the quality gate, drop a line that looks like a secret whole.)
    When the app's output itself should not be in a PR, set
    `publish_app_output: false` (below).

  Only `autodev.py app` runs these commands (`up`, `do`, `down`), exactly as
  written, on a POSIX system; the coder adds arguments, never a command
  (an `exercise` command must start with the command it runs, never with
  `<args>`). It writes what ran to
  `.auto-dev/evidence/running/transcript.jsonl` and always stops what it
  started. A recipe's commands should not change a file git tracks or would
  add (ignored paths and `$AUTO_DEV_RUN_DIR` are fine): `app down` puts back
  a file that was changed or deleted while the app was up, keeping the
  changed version, lists a file that appeared and leaves it in place, and
  reports both; when the recipe did it, fix the recipe. A file that appeared
  is also recorded (`.auto-dev/app-appeared.json`): it stays out of the
  change set and the tree hash, `autodev.py commit` refuses while it is
  there, and `next` stops and asks the user to delete it or list it in the
  repository's local exclude file before the next commit, so it never ships
  in the PR.

  The recipe is a profile key only. A repo's `.auto-dev.yml` may set
  `run_recipe: none`, which turns off the one the profile holds, and nothing
  else: `validate-config.py` refuses a recipe block there and `init` never
  takes one from it, because a start command runs on your machine and a file
  in the repo is nobody's confirmation of it. `profile.md` records the recipe
  on its Run recipe line, and the run uses it only when
  `.auto-dev/profile-origin.json` records your saved profile or a draft you
  confirmed at the profile question as the profile's origin. That file and
  `state.json` are plain files in the run's scratch directory, so the rule
  is a record of what you confirmed, not a guard against a worker that
  rewrites them: the same exposure `run gate` has for the gate's commands.
  Without a recipe, or with it turned off, the coder's running-system
  pass is reported as not run, with the reason; that is never a pass and
  never a failure. A
  saved profile from before this key has none: add the block by hand, or
  delete the file to have the next run research it.
- **`publish_app_output`** (optional, default `true`) — whether the PR
  description shows what the coder ran against the running app: each
  `exercise` command line as run and the last lines of its output, with what
  looks like a credential replaced by `<redacted>`. Set it to `false`, in the
  profile or in `.auto-dev.yml`, when that output may hold what a PR should
  not (personal data, internal hosts, anything the redaction cannot know):
  the description then says which way the app was used, what was expected and
  the exit code, and names any file the command left, and shows neither the
  command line nor the output. The evidence is kept and checked either way.
- **`old_code_runs`** (optional, default `true`) — whether the coder may
  run a probe on the old code (`autodev.py run … --old-code`,
  `agents/coder.md`, _Verify your work_, step 7, whose rules for it are in
  `templates/instructions/coder/old-code.md`). That run copies the commit the worktree was
  cut from to a throwaway folder, runs the profile's `setup` there and then
  the probe's command. Only the files are isolated: both run as the user,
  with the worktree's seeded env files, so a setup or a suite that creates,
  migrates, resets or seeds a shared service (a database, a queue, a
  container it starts) would do it again from the old code, to the service
  the worktree's own tests use. Set `false` for such a repo: `--old-code`
  then runs nothing and answers `OLD_CODE_NOT_RUN`, the coder's brief says
  so, and `SPEC_EVAL.md` reads `Not checked`. The profiler sets it when it
  sees such a setup; `.auto-dev.yml` can set it either way. `profile.md`
  records it on its Old-code runs line.
- **`sensitive_paths`** (optional) — globs of files the repo declares
  sensitive: sign-in, session, access-control, payment or secret-handling code
  under a path whose words don't name the area (`src/middleware.ts`). Once the
  build's quality gate is green, the risk re-check `next` runs makes the
  run high-risk when a changed file matches one. A glob is matched, case-sensitively, against the path from the repo
  root: a pattern with no `/` matches a file name at any depth; a pattern with
  a `/` anywhere (leading, inner or trailing) is anchored at the repo root, so
  unlike gitignore `users/` matches only the root `users/` directory (write
  `**/users/` for any depth); a trailing `/` means everything under it; `*` and
  `?` never cross a `/`; a whole `**` segment spans any number of folders, none
  included. There are no character classes, braces or `!` negation (a `[` is
  literal). The profiler proposes them; a glob that matches no file yet is not
  an error. A list in `.auto-dev.yml` replaces the profile's whole list.
- **`ci`** (optional) — the CI provider. When absent, Phase 1 reads the repo's CI
  config to find it.
- **How the repo writes a commit and a PR** (all optional): what the commit
  step and the PR description follow, so a run's commit and PR read like the
  repo's own rather than auto-dev's (`references/ship.md`, sections 3 and 5).
  The profiler researches them once, from the repo's written rules and the
  checks its CI runs (CLAUDE.md, AGENTS.md, CONTRIBUTING, a commit-message
  lint config, a title check), its PR templates, then the user's own
  CLAUDE.md and commit or PR skills, then the repo's recent commits and
  merged PRs; you confirm them with the rest of the profile. Where they
  conflict, `.auto-dev.yml` and the saved profile come first, then the
  repo's written rules and CI, then what is on your machine, then history,
  then auto-dev's default. Without any of them, the commit gets a
  Conventional Commits subject, the PR the commit's subject as its title,
  and the repo's default PR template, if it has one, is the description's
  skeleton; a profile saved before these keys works unchanged.
  - `commit_format` — how a commit subject is written here, one line with an
    example. `profile.md` records it on its Commit format line, and `next`'s
    commit step asks for a subject in that form. Without it, a Conventional
    Commits subject.
  - `pr_title_format` — how a PR title is written, one line with an
    example, when titles take a form the commit subject doesn't. With it,
    `next` asks for a title of its own when the PR opens (`pr publish
    --title`); without it the PR is titled with the commit's subject.
  - `pr_body` — `template`, the repo path of the PR template to follow
    when it is not GitHub's default one (a template in a
    `PULL_REQUEST_TEMPLATE/` folder, say); `evidence_heading`, the heading
    the evidence block goes under (it takes the template's section of that
    name, or is added; never one that holds the summary, such as Summary or
    Description, which `validate-config.py` refuses); `sections`, for a repo with no template, the
    headings its recent merged PRs use, in order. Without them the default
    template is the skeleton, the evidence goes under its first testing
    section, else `## Verification`, and a repo with no template gets a
    Summary.
  - `pr_guidance` — files with written rules for commits and PRs that the
    orchestrator reads before it writes the subject, the title and its
    sections of the description: the repo's own first (repo paths), then
    your own (absolute paths, or `~/…`; a skill's instructions are read,
    the skill is never run). Your own files go only in the profile you
    confirmed: in `.auto-dev.yml`, a file anyone can commit, `validate-config.py`
    takes only paths inside the repo, and a repo path that leads out of it
    is left out wherever it is set. A path not there is left out, and
    `profile.md`'s PR guidance line names it as not found.

  Whatever they say, the PR opens as a draft, the evidence block (the
  acceptance results, quality gate, reviews, overrides, assumptions to check
  and the commit they were checked at) is in it, and it ends with the
  `Generated with [Claude Code](https://claude.com/claude-code)` line.

## Testing the profile before the plan

Every run runs the whole gate once before the plan, the whole test suite
included even when CI is watched. Once the run's worktree is set up, the
first `next --dir` has the orchestrator run `autodev.py quality-gate --base`:
every check of the gate once, whole, on the untouched code. It is a script,
no worker. Its reports go to `.auto-dev/base-gate/` (each check's whole output
beside its report), and the run to `state.json`'s `base_gate`, apart from the
change's own gate runs. A resumed run doesn't run it again unless the gate
changed (a different command, a check added or dropped); once the planner
has started, it never runs again. A check that changes the tree runs once
more: it is red only when the tree changes again, and what it wrote is put
back either way. A green result is cached per (commit, gate, setup) beside
the repo's saved profile (`<repo>.base-gate.json`), when the repo has a save
path and the worktree holds nothing beyond its commit: the next run on the
same commit takes it and runs nothing (`scripts/lib/base_gate.py`).

- **All green:** the plan starts; nothing is asked.
- **A check red there** is asked about before the plan, one question per
  check with its output (`gate base <answer> --report <REPORT>`):
  - _Fix it in this run_: the planner's brief and the coder's name the check
    (their `base_red` line); the plan gives it a build step, and the coder
    fixes it and records a `- new step:` deviation naming it, which the
    ready-for-review gate shows. Until it is fixed, the gate holds it red as
    usual.
  - _Sign it off as already red_: the check doesn't block the quality gate
    while it fails only the way it did there: every line of its whole
    output, with line:col positions, durations, timestamps, hex addresses and
    temp-folder paths taken out, is a line the base run's output had. Fixing
    some old failures, or printing them in another order, is fine; a summary
    line whose failure count fell, or a total of tests run, is not a new
    failure, while one whose failure count rose is. New failures are the
    coder's to fix: the correction for them names the new lines. The PR's
    quality-gate section names the check as red on the base branch before
    this change, signed off (red before this change, for a run whose branch
    held commits of its own). CI that runs the check stays red: the CI stop
    names the sign-off, and the user decides.
  - _Stop_: the run stops (stop 19).
- **A check that failed only on the run's own files** (every path in its
  output is under `.auto-dev/`, since the base run runs once `.auto-dev/`
  exists) isn't asked about: it is the coder's to fix in this run, by the
  ignore-file rule in `agents/coder.md`, and the work log says so. When its
  output names other files too, the question says how many of its lines name
  the run's own files.
- **A check whose command can't run at all** goes to the `profiler` first:
  exit 126 or 127, or output tied to the command itself, never to a test's
  own text (the shell's "not found" naming the check's own executable, npm's
  `Missing script:`, `No module named <the command's tool>`, cargo's `no such
  subcommand`, clap's `unrecognized subcommand`, Gradle's `Task '…' not
  found`, or `usage:` as the output's first line). The profiler gets its
  output and the run's profile file (the saved file whole, the checks this
  run left out included, so a fix saved over it keeps them), to fix only what
  keeps it from running (the command, or the setup step its tool needs). Its
  fix is shown to the user as a diff against that file and confirmed as at
  setup: _Use it and save it for this repo_ (only when the repo has a save
  path), _Use it for this run only_, _Change something_ (the profiler redoes
  it as the user says), _Keep the profile as it is_, or _Stop_ (`gate profile
  <answer>`). A fix the user accepts becomes the run's profile (and the saved
  file, on save; `profile-origin.json` names it), less the checks the user
  left out of this run at setup; `profile.md` is written again, setup runs
  again when the fix changed it, and only the checks it changed run again on
  the untouched code (all of them when setup changed; none when nothing did).
  A check still broken after that, kept as it was, or whose fix the profiler
  couldn't make valid twice running, is asked about as a red check, without
  _Fix it in this run_ (no code change fixes a command). When the repo's
  `.auto-dev.yml` sets `gate`, the check is the repo's to fix and goes
  straight to the red-check question.

## Saved profiles

A saved profile is one YAML file per repo, on the user's machine, named after the
repo's `origin` remote so every clone and worktree of that repo maps to the same
file:

```
<profiles-dir>/<host>/<owner>/<repo>.yml
```

`git@github.com:Acme/Web-App.git` and `https://github.com/acme/web-app` both map
to `~/.config/auto-dev/profiles/github.com/acme/web-app.yml`: lowercased, `.git`
dropped, and a nested path (a GitLab subgroup) keeps every segment.
`<profiles-dir>` is `$AUTO_DEV_PROFILES_DIR` if set, else
`$XDG_CONFIG_HOME/auto-dev/profiles`, else `~/.config/auto-dev/profiles`.
`scripts/profile-path.py` applies this convention (`next --repo` runs it);
never build the path by hand. A fork has its own `origin`, so it gets its own file.

The file is the user's: they can edit it, or delete it to have the next run
research the profile again. Its commands run verbatim, like a profile's, so it
belongs only in the user's own home directory, never in a repo. It is kept out of
`~/.claude/`, which Claude Code protects: every write there prompts, whatever the
allow rules say.

## Permissions

The saved profile lives outside the working directory. `autodev.py` reads and
writes it (the orchestrator never does), so no `Read` or `Edit` rule is
needed for it; but the Bash sandbox (when the user has turned it on) blocks a
script's writes outside the working directory. A run also runs the helper
scripts and the profile's commands through Bash, in a worktree outside the
working directory, and each new command or path can prompt. Show the user the
guidance below at the profile question, and again when saving the profile
failed. Fill in the real `<profiles-dir>`, `<metrics-dir>`, `<skill-dir>` and
commands (the profile question's `SUMMARY` names the paths). **Never edit the user's
settings files yourself**: the user decides what to allow.

Guidance to show (adapt the paths):

> **Let auto-dev save this repo's profile and each run's metrics.** `autodev.py`
> writes both. If you use the Bash sandbox, add
> `"sandbox": { "filesystem": { "allowWrite": ["~/.config/auto-dev"] } }` to
> `~/.claude/settings.json` (your user settings, which apply in every repo), so
> the script can write there: the profile, and the copy of each run's
> `metrics.json` that outlives its worktree. If you moved either folder (you set
> `AUTO_DEV_PROFILES_DIR`, `AUTO_DEV_METRICS_DIR` or `XDG_CONFIG_HOME`), allow
> each moved folder instead: `<profiles-dir>` and `<metrics-dir>`.
>
> **Let the run's scripts and files go without asking.** Add these to the same
> `~/.claude/settings.json`. Replace `<home>` with the absolute home folder (a
> Bash rule matches the command's text, so `~` does not work there). Use the
> real `<skill-dir>` path for a plugin install; `*` stands for the version:
>
> ```json
> {
>   "permissions": {
>     "allow": [
>       "Read(~/.claude/plugins/cache/auto-dev-marketplace/auto-dev/**)",
>       "Bash(python3 <home>/.claude/plugins/cache/auto-dev-marketplace/auto-dev/*/skills/auto-dev/scripts/autodev.py *)",
>       "Bash(python3 <home>/.claude/plugins/cache/auto-dev-marketplace/auto-dev/*/skills/auto-dev/scripts/check-fresh.py *)"
>     ]
>   }
> }
> ```
>
> - The `autodev.py` rule also covers `autodev.py run`, which workers use to
>   run this profile's gate and test commands in the worktree. It runs only
>   the commands in the profile you confirmed, never one a worker writes. A
>   worker can add arguments after `--`, each quoted as one argument: no
>   shell syntax, though the command's own options (a config file, a setup
>   script) still reach its tool. It covers setup too (`next --repo`), which
>   finds, checks and saves the profile. With `--old-code`, which the coder
>   uses to run a probe on the code as it was before the change, `run` runs
>   the same commands, after the profile's `setup`, in a throwaway copy of
>   that commit in the system's temporary folder, and removes the copy. Only
>   the files are isolated, not the environment: if your setup or tests
>   create, migrate or reset a shared service (a database, a container), that
>   second setup reaches the same service. Set `old_code_runs: false` in
>   the profile or `.auto-dev.yml` to turn these runs off.
> - The same rule covers `autodev.py app`, which starts this repo's app
>   with the profile's run recipe (`run_recipe`), when it has one, so the
>   coder can use it: the recipe's `seed`, `start`, `ready`, `stop` and
>   `sign_in` commands, and its `exercise` commands with the coder's
>   arguments, each quoted as one argument. Read those commands before you
>   confirm the profile: a start command opens a port on this machine, and
>   the coder's arguments reach the `exercise` command's tool as they are,
>   so they can name any address and pass any option that tool takes, though
>   never a second command. A recipe comes only from this profile, never from
>   the repo's `.auto-dev.yml`.
>   Leave `run_recipe` out, or set `run_recipe: none` in `.auto-dev.yml`, and
>   nothing is started.
> - To have the run's commit and PR follow your own habits too, add
>   `Read(~/.claude/CLAUDE.md)` and `Read(~/.claude/skills/**)` (your
>   `$CLAUDE_CONFIG_DIR` instead, if you set it): the profiler reads your
>   CLAUDE.md and your commit or PR skills there, as guidance it records in
>   the profile. Add a `Read(...)` rule for each file of your own that
>   `pr_guidance` names: the orchestrator reads it before it writes a commit
>   subject or the PR. Without these the profiler skips your own files and
>   says so under its questions, and the run follows the repo's rules alone.
> - One rule per script, so any can be left out. The `autodev.py` rule also
>   covers the test-integrity audit and mutation testing: `autodev.py verify
>   prep` runs `check-tests.py`, and `autodev.py mutants run` runs `mutate.py`,
>   which edits the run's worktree to plant bugs and restores every file.
>   `mutation.max: 0` turns mutation off; `mutation.standard_max: 0` turns it
>   off on standard-risk runs only.
> - The `*` for the version survives upgrades but also matches `..` and spaces.
>   Pin the version for a strict rule, and redo it after an upgrade. Never
>   start a rule with `*`: it allows any folder.
> - Without the plugin, the scripts are at
>   `<home>/.claude/skills/auto-dev/scripts/<name>.py`.
> - The run works in a worktree beside the main checkout, outside the folder
>   Claude Code started in. Add `Read(//<parent>/<repo>-*/**)` and
>   `Edit(//<parent>/<repo>-*/**)`, with `<parent>` the absolute path of the
>   folder that holds the repo (for a worktree the user made, allow its own
>   path instead). With the Bash sandbox on, add that folder to `allowWrite`
>   too.
>
> **To run this repo's own commands yourself without prompts** (a run doesn't
> need these: setup runs in `autodev.py next`, and workers run the gate
> through `autodev.py run`), add its setup and quality-gate commands to the
> main checkout's `.claude/settings.local.json` (not committed; it applies
> only to this repo):
>
> ```json
> {
>   "permissions": {
>     "allow": [
>       "Bash(npm ci *)",
>       "Bash(npm test *)"
>     ]
>   }
> }
> ```
>
> A rule matches the command's text, so use the commands exactly as the profile
> lists them; a trailing ` *` also allows extra arguments. Allow only commands
> you trust to run unattended. Optional: `Bash(gh run list *)`,
> `Bash(gh run view *)`, `Bash(gh pr checks *)`, `Bash(gh pr view *)` and
> `Bash(gh repo view *)` for the CI and PR lookups, which the coder uses to
> read a red run's logs (`gh api` can also write, so allow it only if you
> accept that); the Jira tools, if a ticket is used
> (`mcp__<server>__getJiraIssue` and the transition tools); and
> `Skill(code-review)` and `Skill(security-review)`.

The commands in the last snippet are an example in TypeScript; list this run's
`setup` and `gate` commands there. Rules in `.claude/settings.json` or
`.claude/settings.local.json` apply in the directory Claude Code was started
in: the main checkout, also when the run works in a worktree `init` made, or
the worktree you made when the run started in it.

## Monorepos, umbrellas, and multi-stack repos

- **Workspaces** (example in TypeScript: `workspaces` in the root
  `package.json`, or `pnpm-workspace.yaml`): run the `gate` in the package the
  task touches (`npm test -w <package>`). Record the layout in `profile.md` and
  pass it as a test note so the coder runs the right package's suite. The
  profiler describes the repo's layout in the profile's `test_notes`; which
  package a task touches is the run's call, so it goes in `profile.md`, never in
  the saved profile.
- **Polyglot monorepo** (e.g. a JS frontend + Python backend): scope to the
  package the task actually touches. Detect the sub-package from the task/ticket
  and the files in play, and use that package's own `gate`; record with
  `autodev.py note` that the other packages were out of scope.
  If the task genuinely spans packages, that's a sign it is OVERSIZED (the planner's
  size check).
- When scoping is ambiguous, surface it rather than guess.

## Repo-local override — `.auto-dev.yml`

A project can commit a `.auto-dev.yml` at its repo root to override anything the
profile got wrong, or to declare project-specific conventions. It is
NOT scratch and is NOT excluded from git. Keys mirror the profile plus repo/CI/Jira
settings; anything present overrides the resolved value. Example in TypeScript:

```yaml
# .auto-dev.yml  (committed at repo root; all keys optional)
stack: typescript             # the stack's name, recorded in profile.md (selects nothing)
setup: ["npm ci", "npm run build"]
gate:
  - { kind: lint, command: "npx eslint . --max-warnings 0", report: "LINT.md" }
  - { kind: test, command: "npm test",                      report: "TEST.md" }
branches:
  base: develop               # base branch to cut from and target with the PR
  prefix: feature             # branch-name prefix
ci: circleci                  # github-actions | circleci | gitlab | none
ci_timeout_minutes: 30        # bound on CI watching; then the gates show CI as not monitored
iteration_budget: 4           # revise rounds per task
checkpoint_events: 80         # events one session writes before `next` checkpoints it
continue_workers: true        # false: every follow-up job goes to a fresh worker, never to the one that did the job before it
worktree_files: [".env"]      # gitignored files to seed the run's worktree with
symbol_lookup:                # code-index commands instead of grep; <symbol> is the name
  definition: "<index-tool> definition <symbol>"
  references: "<index-tool> references <symbol>"
property_testing: "<library>" # the repo's property-based testing library; `none` turns the profile's off
run_recipe: none              # turn off the profile's run recipe: the only value accepted here
old_code_runs: true         # false: the coder never runs a probe on the old code (setup or the suite writes to a shared service)
publish_app_output: true    # false: the PR description shows no command line and no output of the running app
sensitive_paths: ["src/middleware.ts"]  # files the risk re-check treats as sensitive; replaces the profile's list
security_docs:                # the security directives every worker must obey, used
  - "SECURITY.md"             # instead of the repo defaults; [] turns them off, and
  - "docs/security/authz.md"  # a listed path that doesn't exist is dropped with a warning
commit_format: "<area>: <summary>"  # how a commit subject is written here; replaces the profile's
pr_title_format: "<summary> (<ticket>)"  # how a PR title is written, when not as the commit subject
pr_body: { evidence_heading: "Testing" }  # the template, the evidence's heading, or recent PRs' sections
pr_guidance: ["CONTRIBUTING.md"]  # the repo's written rules for commits and PRs (repo paths only here)
pr_review:
  inline_comments: false      # once the reviews finish, post the findings left open or advisory on the PR
gates:
  post_plan: true             # force the post-plan gate (end of Phase 2) on for this repo
  open_pr: false              # ask before the first push (default off: the draft PR opens before review)
mutation:
  max: 20                     # mutants kept across the coder's verifications on a high-risk run (0 = off on every run; at most 50)
  standard_max: 3             # the same cap on a standard-risk run (0 = off there; never more than max)
jira:
  states:                     # map pipeline milestones to this board's state names
    in_progress: "In Progress"
    in_review: "In Review"
    done: "Done"
```

Resolution order (last wins): **saved or researched profile → `.auto-dev.yml`**.
The fully-resolved values are written to `.auto-dev/profile.md`.

`iteration_budget`, `ci_timeout_minutes`, `checkpoint_events`, `continue_workers`, `security_docs`,
`pr_review`, `gates.post_plan`, `gates.open_pr`, `mutation.max` and `mutation.standard_max` are not stack settings, but they resolve the
same way and land in the same `profile.md`: the budget is in
`references/tables.md`; the coder reads the mutation cap. A high-risk run
gets `mutation.max`; a standard-risk run gets `mutation.standard_max`, kept
small because each mutant is one scoped test run (3 mutants and the timed run
that sizes them are four scoped runs), and its mutants go only on lines a
condition's outcome turns on. Turn mutation off only for a repo whose suite
cannot run a scoped subset in seconds. `continue_workers` (default `true`)
lets `next` send a follow-up job to the worker that did the job before it, in
the same session (its `CONTINUE` line, `SKILL.md`'s _The loop_), and the same
way ask a worker that ended with no result file to write it, or send a job
blocked twice running back once; `false` sends every job to a fresh spawn,
and a second `blocked` stops.
