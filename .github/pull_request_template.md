<!-- Title: "<type>: <summary>" (see CLAUDE.md, Branches, commits and PRs).
This PR will be squash-merged, so the title becomes the commit on main. -->

## Summary

<!-- What changes and why, in plain sentences. For a release, name the version
(e.g. "7.0 → 7.1") and say what a user has to do on upgrading. -->

## Testing

<!-- What you ran and what you saw. At least: ruff check ., python3
tools/check-repo.py, python3 tools/run-tests.py. For a script change,
the before/after on a case that shows the fix. For a change to what a run does,
the benchmark groups you ran and bench/compare.py's result. Say what was NOT
tested. -->

## Docs

- [ ] README.md updated for any behavior change (checklist in CLAUDE.md), or not needed because: …
- [ ] Version bumped and an *Upgrading* note added, if what a user sets up or sees changed (into a release branch: an `Upgrade note:` line in the Summary instead; see CLAUDE.md, Versioning)
- [ ] Benchmark run, if what a run does changed (see CLAUDE.md, The benchmark)

## Not included

<!-- Anything deliberately left for later. Delete if none. -->
