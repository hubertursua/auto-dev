# W5: Evidence for later folds

**Branch** `feat/fold-evidence-metrics` · **PR title** `feat: record what the panel, the triager and lookups contribute`
· **Into** `feat/release-6-0-0` · **Depends on** W1

## Why

Three folds are plausible and 6.0.0 makes none of them, because nothing yet
says whether they would cost quality (`01-findings.md`, *Some folds need
numbers first*). This workstream adds the numbers to `metrics.json`, so real
runs after the release decide them. It changes no step of the pipeline.

## What to record

All counts and worker names only; no finding text, path or code, as
`lib/metrics.py` already promises.

**The review panel (high-risk runs).** From the panelists' reports and the
judge's judgment (`lib/judgment.py` already parses both, and `raisers` says
who raised a finding): per panel slot, findings raised, findings kept as
must-fix or advisory, and findings **only that slot raised** that were kept.
Also: re-votes held, and how many changed the outcome.

**The triager's CI mode.** Per CI triage: the class returned (`CODE`,
`INFRA`, `FLAKY`, `SECRET`, `UNKNOWN`), and, with W1, its seconds and tokens
and those of the coder correction that followed a `CODE`.

**Lookups.** Per lookup: which step asked (the saved-profile check that
`next --repo` briefs itself, or a question of the orchestrator's own), the
result (`ANSWERED`, `OUT_OF_SCOPE`), and with W1 its seconds and tokens. If
`state.json` doesn't record the orchestrator's own lookups today, record the
ones `brief lookup` writes.

## The decision each number feeds

Written here so the next release doesn't have to guess what was meant. Each
fold is still its own PR, kept only if the measured set holds.

| Fold | Try it when | Leave it when |
| ---- | ----------- | ------------- |
| One reviewer with three lenses, in place of the panel | across at least 20 high-risk runs, findings only one slot raised and the judge kept are rare (under 1 run in 10 has one) | a lone finding is kept often: the panel is finding things one reader misses |
| The coder reads red CI itself | most triages return `CODE` and the triager's time is a large share of the correction | the other classes are common (they never reach the coder), or the saving is small. The triager has no write access and reads untrusted text; that is worth some seconds |
| A script answers the saved-profile lookup | that lookup is most of the lookups, and its question has a fixed form a script can answer from the profile and the repo's files | its answers vary in ways a script can't tell apart |

The thresholds are starting points. Change them with the data, not before.

## Files

`skills/auto-dev/scripts/lib/metrics.py`, `lib/judgment.py` (only if a
helper is missing), `lib/cmd_next.py` or `lib/cmd_work.py` (to keep what
state would forget, as `metrics.py`'s docstring describes), the comparison
script from W1 if it should print these, `README.md`, tests.

## Tests

`tests/test_autodev.py` or `tests/test_next.py`: a high-risk run's
`metrics.json` has the per-slot counts, with a finding one slot raised
counted as that slot's alone; a CI triage is tallied by class; a lookup is
tallied by who asked. A standard-risk run has the keys with `null` or zero.

## Docs

- `README.md`: *The `.auto-dev/` scratch directory*, one sentence on what
  `metrics.json` adds.
- `Upgrade note:` none needed beyond W1's.

## Done when

The three checks and the identity check pass, and the three tables of
numbers appear in a run's `metrics.json`.
