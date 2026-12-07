<!-- auto-dev: part of the coder's instructions (_Verify your work_): step 8's re-check of a kept mutant set. `autodev.py brief` puts everything below this comment into the brief's `part_mutation_recheck` line when the run's mutation cap is above 0, as `part_mutation` is; otherwise that line is `none`. Moved from the verifier's instructions when the coder took over its work (6.0); the double-braced `part_mutation_recheck` line in mutation.md, beside this file, marks where it goes. -->
   - RE-CHECK (evidence/mutation-set.json is there: an earlier job chose the
     set, or your own run before a fix in this job did): first, add new
     mutants ONLY on changed source lines that are not
     in evidence/mutation-base.diff (code written since the set was chosen),
     within the cap, and append them to mutation-set.json. Then run
     `python3 {{skill_dir}}/scripts/autodev.py mutants select --dir {{artifact_dir}}`.
     It compares the code now with the tree the last finished pass tested,
     and prints one token:
     `RERUN_ALL` — run the whole set, as a first pass does. Its `reason:` line
     says why: an existing test line was changed or removed, a test file was
     deleted, renamed or replaced, a skip or focus marker was added, a test-runner config
     changed, or there is no usable record of the last pass.
     `RERUN` — run only its `rerun:` mutants. Each `carried:` mutant keeps its
     earlier killed or timeout result and is not run.
     `CARRY_ALL` — every mutant keeps its earlier result: write `[]` to
     mutants.json and still run `mutants run` below, which records the pass.
     Exit 2 — when its `ERROR:` line names a problem in mutation-set.json
     that you can repair (for example two entries for one id: rename the newer
     one), repair it and run `select` again, so that `record` later repeats
     the selection that ran. When the set can't be repaired, write the
     mutation check as "not run" with that line. On any other exit 2, carry
     nothing forward: run the whole set.
     Find each mutant you run at its current line (its code may have moved).
     One whose code is gone leaves the set: delete its entry from
     mutation-set.json, and do not run, count or carry it.
