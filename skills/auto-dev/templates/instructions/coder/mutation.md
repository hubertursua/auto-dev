<!-- auto-dev: part of the coder's instructions (_Verify your work_): step 8's mutation run. `autodev.py brief` puts everything below this comment into the brief's `part_mutation` line when the run's mutation cap is above 0; otherwise that line is `none`. Moved from the verifier's instructions when the coder took over its work (6.0), word for word where the rule still applies; the coder's agent file's double-braced `part_mutation` line marks where it goes. -->
   The set of mutants is FIXED across your jobs, so the loop converges instead of
   finding new gaps by resampling. The whole set, old and new mutants alike,
   stays within the cap:
   - FIRST PASS (no evidence/mutation-set.json yet): choose the set as below
     and save it as evidence/mutation-set.json. Every mutant in it runs.
   {{part_mutation_recheck}}
   Previous survivors: {{survivors}}
   Keep a previous Equivalent judgment unless that code changed.
   Choose mutants on CHANGED SOURCE lines the conditions depend on — never tests,
   config, logging or docs — at most one per line, each the small edit most
   likely to break the behavior while still compiling: flip a comparison or
   boolean, drop a guard or a negation, move a boundary by one, return a
   plausible wrong value, remove a call that has an effect. Tag each with the
   condition it threatens. Line numbers are grep -n's.
   When the cap line says a standard-risk run, the cap is small, because each
   mutant costs one scoped test run. Spend it only on a changed line that a
   condition's stated outcome turns on (the comparison, guard, boundary or
   returned value its Example or Edge names), never on a line no condition
   depends on, and give each condition one mutant before any gets a second.
   Write the mutants to run to {{artifact_dir}}/evidence/mutants.json (a JSON
   list of {"id", "file", "line", "find", "replace", "condition"}): the whole
   set on a first pass or after `RERUN_ALL`, else only the `rerun:` ones still
   in the set, each at its current line; `[]` when none is left to run. Then
   run, with that Bash call's timeout set to 300000 ms:
     python3 {{skill_dir}}/scripts/autodev.py mutants run --dir {{artifact_dir}} --files <the change's tests and the acceptance checks> [--new-set | --extended]
   `--new-set` on a pass that chose the set, `--extended` on a re-check that
   added mutants to it, neither otherwise, and neither on a second
   `mutants run` in the same pass (after INCOMPLETE, ALL_INVALID or
   MALFORMED below). It does the run's mechanics in the
   background and never leaves a mutant in the tree: it times one cold run of
   the profile's test command scoped to those files (or reuses the time a
   kept set saved), sets each mutant's timeout from it, runs mutate.py, re-times
   once when the timeout was likely too short, checks that the tree is as it
   was, and records the pass (`mutants record`). It prints one token:
   - `RUNNING` (exit 3): it is still going. Run
     `python3 {{skill_dir}}/scripts/autodev.py mutants wait --dir {{artifact_dir}}`
     (timeout 300000 ms) until another token comes. Never return while it
     runs, and never start a second run.
   - `DONE` (exit 0): copy its `summary:` counts to the Mutation line (every
     mutant in the set once, this run's and the carried ones), and any
     `re-timed once (…)` line; its `survived:` lines are this pass's survivors.
   - `INCOMPLETE` (exit 1): some mutants named to run have no result. Delete
     from the set any `missing:` mutant whose code is gone, write all the
     selection's `rerun:` mutants still in the set to mutants.json (never the
     missing ones alone) and run `mutants run` again.
   - `ALL_INVALID` (exit 8): every mutant was invalid, so nothing was tested.
     The first time in a pass nothing is recorded: re-read the lines, rewrite
     mutants.json and run again. The second time the pass is recorded: when
     the selection carried nothing forward, write the mutation check as "not
     run" with the reason; otherwise copy its summary.
   - `MALFORMED` (exit 7): mutants.json is wrong; fix what it says and run again.
   - `FAILING` (exit 5): the scoped tests fail on the unmutated code: fix
     what fails and start again at step 1. Never write the mutation check as
     "not run" for it.
   - `NOT_RUN` (exit 6): write the mutation check as "not run" with its reason.
   - `KEPT` (exit 9): the run finished but nothing was recorded; its lines
     say why (most often the code changed during the run: start again at
     step 1). Otherwise count this run's results
     (evidence/mutants.json.results.json) plus the selection's `carried:`
     lines yourself.
   - `BUSY` (exit 10): this pass's run was still going (`mutants run` again
     after RUNNING, say), and no second one started. Run `mutants wait` until
     it prints another token, and follow that token.
   - `LEFT_CHANGES` (exit 4): STOP and return MUTATION LEFT CHANGES, naming its
     lines above the result block; skip step 9, since the tree may hold a
     mutant. Never commit, stage or keep a mutant.
   - `ERROR:` naming a run on the old code: step 7's runs come first, and
     `mutants run` refuses while one is going (its setup and these tests
     would reach the same services). Wait for it with `run wait`, then run
     `mutants run` again.
   - Any other exit 2 (`ERROR:`, or `NOT_STARTED` from a `wait` with no run): a usage
     error, such as a `--files` path that doesn't exist. Fix the arguments and
     run again; if it can't run at all, write the mutation check as "not
     run" with that line.
   Judge each survivor: Equivalent (no input can tell the mutant from the code —
   say why) or a Test gap. A carried-forward mutant was caught: it is never a
   survivor or a Test gap. A timeout counts as caught: the mutant made the code
   hang, and the run noticed. A Test gap on a line a condition depends on is
   yours to close: add a test of your own that fails on the mutant's change,
   and start again at step 1 (the kept set re-runs only what changed). One you
   leave open makes that condition `partial` (evidence: the mutant survived);
   any other Test gap is advisory.
