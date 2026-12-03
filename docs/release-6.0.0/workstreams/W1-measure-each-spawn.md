# W1: Measure each spawn

**Branch** `feat/spawn-metrics` · **PR title** `feat: record each spawn's wall time and tokens in metrics.json`
· **Into** `feat/release-6-0-0` · **Depends on** nothing

## Why

The article's method is to fold one subagent and compare. `metrics.json`
holds counts only (`skills/auto-dev/scripts/lib/metrics.py`), so today a
change to the pipeline can't be shown to save anything. Every later
workstream reads what this one adds.

## What to build

**1. Wall time, from the state. Required.**

- A brief's entry in `state.json` already has `at`, the time it was issued
  (`write_brief` in `lib/cmd_work.py`). Add the time its result was recorded
  (`record_job` / `record_ok`, same file), and keep one pair per attempt, so a
  brief sent again after a refusal or a turn cap has a time for each attempt.
- In `metrics.build`, add for each spawn: worker, mode, attempt, seconds, and
  whether the result was accepted or refused. Add totals by worker and for the
  run. Add the seconds between `next` printing a human gate and the answer
  being recorded, kept apart from worker time, so a run's total can be read
  with and without the time a person took.
- Seconds between two `next` calls is what the script can see. It includes
  the orchestrator's own turn. Say so in the docstring.

**2. Tokens, from a hook. Optional at run time.**

Start with a spike, and write what it finds in the PR:

- Claude Code documents that a plugin can ship hooks in `hooks/hooks.json`,
  that `SubagentStop` receives `session_id`, `transcript_path`, `agent_id` and
  `agent_type`, and that a subagent's transcript is stored per session. It
  also documents that the Agent tool's result reports tokens for the final
  request only, not the whole run. So a whole spawn's tokens come from its
  transcript. Check each of these against the current docs
  (<https://code.claude.com/docs/en/hooks.md>,
  <https://code.claude.com/docs/en/sub-agents.md>,
  <https://code.claude.com/docs/en/plugins-reference.md>) and by running a
  hook once: the summary these notes came from was partial.
- If it works: a hook script, standard library only, that on `SubagentStop`
  for an `auto-dev` agent type sums the usage in that subagent's transcript
  (input, output, cache read, cache write) and appends one line to a file
  outside any worktree, keyed by session and agent id. `metrics.build` then
  matches lines to spawns by agent type and time window. The hook exits 0
  whatever happens: a hook that fails must never block a worker from
  stopping.
- If it doesn't work, or works only in some installs (the symlink install has
  no plugin, so no hook): tokens are `null`. Never estimate them.
- The hook writes counts only. No prompt text, path or code, as the module
  docstring of `lib/metrics.py` already promises for the file.

**3. Format.** Raise `FORMAT` in `lib/metrics.py` to 2. Every new key is
always present; a value that could not be measured is `null`.

**4. A way to compare two runs.** A small `tools/` script (or an `autodev.py`
subcommand, whichever fits the repo better) that takes two or more
`metrics.json` files and prints, per worker, spawns, seconds and tokens side
by side with the difference. The measured-set comparisons in `02-plan.md` use
it.

**5. Name the measured set.** Pick the four evals `02-plan.md` describes and
list their ids in the PR.

## Files

`skills/auto-dev/scripts/lib/metrics.py`, `lib/cmd_work.py`, `lib/state.py`
(new fields), `lib/cmd_next.py` or `lib/cmd_gate.py` (gate times), a new
`hooks/hooks.json` and hook script if the spike succeeds, the comparison
script, `README.md`, tests.

## Tests

- `tests/test_work.py` or `tests/test_next.py`: a recorded result stamps its
  time; a refused result and its retry give two attempts; a gate's wait is
  kept apart.
- `tests/test_autodev.py` (or the file for the new script): `metrics.json`
  has every new key; unmeasured tokens are `null`; the comparison prints the
  difference of two fixtures.
- The hook script, run as a subprocess against a throwaway transcript file:
  sums usage, writes one line, exits 0 on a missing or malformed transcript.

## Docs

- `README.md`: *The `.auto-dev/` scratch directory* (what `metrics.json` now
  holds), *Dependencies* (the hook script and the comparison script),
  *Repository layout* (`hooks/`, if added).
- `Upgrade note:` `metrics.json` is format 2 and adds time and tokens per
  spawn; tokens need the plugin install.

## Done when

The three checks and the identity check pass, a run's `metrics.json` shows
seconds for every spawn, tokens are either real or `null`, and the PR names
the measured set and says what the spike found.
