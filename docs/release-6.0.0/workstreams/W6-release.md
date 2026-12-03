# W6: The release PR

**Branch** `feat/release-6-0-0` · **PR title** `feat!: measure each spawn and fold what a worker repeats (6.0.0)`
· **Into** `main` · **Depends on** every other workstream being merged or dropped

## What to do

1. **Schema.** Raise `SCHEMA` in `skills/auto-dev/scripts/lib/state.py` to 6,
   unless the maintainer chose to let 5.x runs resume (`02-plan.md`, D2).
   In `lib/cmd_resume.py`, a schema 5 run is a 5.x run: `resume` prints
   `OLD-VERSION` and names the last 5.x release to finish it on (5.3 unless a
   later 5.x shipped; check the tags). Update `resume`'s docstring, the
   `OLD-VERSION` row in `skills/auto-dev/SKILL.md`, the messages in
   `lib/state.py` and `lib/cmd_init.py` that name 4.x, and the old-version
   eval fixture and its test (`tests/test_eval_fixtures.py`). Add a 5.x
   fixture beside the existing old-version one.
2. **Version.** `.claude-plugin/plugin.json` to `6.0.0`. Check
   `marketplace.json` agrees, and whether `tools/check-repo.py` pins the
   release and its upgrade section (a commit on the 5.3 release did:
   "Pin the release check to 5.3"); if it does, move the pin.
3. **`UPGRADING.md`.** Add *Upgrading from 5.3* at the top, written from the
   `Upgrade note:` lines of the merged PRs. It must say: a run in flight on
   5.x does not resume, and how to finish it; the removed agent type; the new
   `.auto-dev.yml` key and its default; `metrics.json` format 2; that the
   plugin now ships a hook, if it does, and what the hook writes and where.
4. **`README.md`, whole.** Read it start to finish against the release
   branch's diff from `main`, using the table in `CLAUDE.md` (*Every PR keeps
   README.md current*). Each workstream updated its own sections; this pass
   catches what fell between them.
5. **Evals.** If a fixture repo is available, run the full measured set twice
   on the release branch and put the comparison with the baseline in the PR.
   If not, say so in Testing.
6. **Remove this folder.** Delete `docs/release-6.0.0/` in the last commit.
   Anything in it still worth keeping (the decision rules in W5, the "never
   continue a judge" rule in W4) must by then live in `CLAUDE.md`, a
   reference file or `UPGRADING.md`.
7. **A fresh agent reviews** the whole release diff against `CLAUDE.md`
   before the PR opens.
8. **The PR body** follows `.github/pull_request_template.md`. Its Summary
   becomes the squash commit's body. The maintainer merges it.

## If a workstream was dropped

Say so under *Not included*, with the reason. If W2 was dropped and D2 kept
5.x runs resumable, nothing in the release is breaking: it is then 5.4.0,
titled `feat:`, and the maintainer should be asked before it is opened.

## Done when

`ruff check .`, `python3 tools/check-repo.py`, `python3 tools/run-tests.py`
and `python3 tools/check-identity.py` pass on the release branch,
`python3 tools/check-pr.py --branch feat/release-6-0-0 --title "<the title>"`
passes, and the PR is open into `main` with the measured comparison or a
plain statement that it was not run.
