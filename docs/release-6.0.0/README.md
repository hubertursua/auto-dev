# Release 6.0.0: planning documents

These files plan auto-dev 6.0.0. They are working documents for the agents
that build the release, not user documentation. The release PR deletes this
folder: what lasts goes into `UPGRADING.md`, `README.md` and `CLAUDE.md`.

Read them in this order:

| File | What it holds |
| ---- | ------------- |
| `01-findings.md` | What the article says, how auto-dev compares, and which changes follow from it. Includes the ideas that were considered and dropped, with the reason |
| `02-plan.md` | The overarching plan: goals, the workstreams and their order, the release mechanics, how a change is measured, the decisions still open |
| `workstreams/W1-measure-each-spawn.md` | Record wall time and tokens for every worker spawn |
| `workstreams/W2-one-security-reviewer.md` | Merge the two security reviewer agents into one |
| `workstreams/W3-instructions-on-demand.md` | Give a worker only the instructions its mode and the run's settings need |
| `workstreams/W4-continue-a-worker.md` | Send a follow-up job to the worker that did the first one, instead of a fresh spawn |
| `workstreams/W5-evidence-for-later-folds.md` | Collect the numbers that decide the folds 6.0.0 does not make |
| `workstreams/W6-release.md` | The release PR: version, schema, upgrade notes, clean-up |

Each workstream file is written to be handed to one builder as its brief. It
names the files to change, the rules in `CLAUDE.md` that apply, the tests to
add and what "done" means. A builder still reads `CLAUDE.md` first: it is the
authority on this repo's conventions, and where a workstream file and
`CLAUDE.md` disagree, `CLAUDE.md` wins unless the workstream says it changes
that rule.

Line numbers and counts in these files were read from `main` at 5.3.0
(commit `5ced9ba`). Check them against the code before relying on them.
