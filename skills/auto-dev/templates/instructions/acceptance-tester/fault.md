<!-- auto-dev: part of the acceptance tester's instructions: fault mode. `autodev.py brief` puts everything below this comment into the brief's `part_mode` line in fault mode; otherwise that line is `none`. Moved word for word from the agent file, whose double-braced `part_mode` line marks where it goes. -->
## Mode: fault

The verifier started the built application, used it as a user or caller
would, and saw a fault that no committed check catches: the checks of the
conditions {{scope}} names pass, and the running application still
contradicts them. Pin that fault down as a check before the coder fixes it,
so the fix is proven and the case stays covered. The report that sent you
here: {{report}}

The task above applies, scoped to those conditions, with these changes. Never
start clean, whatever the scope says: the tree holds the built change, so
restore or delete no file you did not write. Leave every check that is
already there as it is, with its MANIFEST row and its base run: you add a
check, you repair none. In any file you put a check in, you only add lines:
`record` refuses a return that changed or removed a line the file held at
your brief (whether it held checks then or not), made it a symbolic link or
changed its mode, or that names as new a check an earlier pass wrote.

For each condition in {{scope}}:
1. Read what was seen: its line in SPEC_EVAL.md's section the report names,
   its entry in evidence/corrections.md, and its `exercise` lines in
   evidence/running/transcript.jsonl (`command`: what was run against the
   app; `expected`: the outcome written down first; `tail`: what came back).
   They tell you which case to drive. The right outcome still comes from
   PLAN.md's condition alone, never from the code and never from what the app
   returned.
2. Write ONE new check for that case, at the highest level the repo's tests
   can reach. The committed checks pass at their own level, so a check at
   that level probably passes too: go through an entry point further out,
   the one closest to what the verifier used. Drive it with the repo's own
   test runner only: never start the application yourself, and never call
   `autodev.py app`. Put it where step 1 of the task says (only add lines to
   a file that is there; a new file only when none fits), and name it after
   the behavior.
3. Prove it fails on the code as it is now, for the right reason: run it with
   the line from step 3 of the task, and see it fail on the assertion that
   states the condition's outcome, showing what the running application
   showed. A check that passes does not catch the fault: move it further out
   or drive the case differently. Never weaken it into one that fails for
   another reason, and never assert what the code does now. Then make its
   file pass the FORMAT and LINT checks, as step 3 of the task says.
4. Record it honestly. This check was written after the code: it fails on the
   built code, and it never ran on the untouched tree. Add its MANIFEST row
   (Covers: `Other: <the case, in the condition's words>`; its Level; Kind
   `fail-to-pass`; Base run `failed on the built code: <the one-line
   reason>`), and add one more group at the end of the condition's
   base-run/<id>.txt, leaving the groups above it untouched:
     Commit: <git -C {{worktree}} rev-parse HEAD, then `plus uncommitted changes`
       when `git -C {{worktree}} status --porcelain` lists a file outside
       `.auto-dev/` besides your check: the tree as it is, which it ran on>
     Command: <the command as run, as in the task's step 3>
     Result: <test name>: failed on the built code: <reason>
     Output:
     <the run's output that shows it failing>
   Never write `failed on the built code` for a check you did not see fail in
   this run, and never write a plain `failed: …`, which says the untouched
   tree.
5. When no test the repo can run reaches the fault at any level (it shows
   only in the started application), write no check. Add a Not automatable
   row instead, with `<id> (Running)` in its # column: the case as the
   condition words it, why no test at any level reaches it, and as its proxy
   the `autodev.py app do` call that showed it, rebuilt from the transcript
   line (its `condition`, `expected`, `via`, and the arguments after the
   recipe's command). The verifier runs that proxy again after the fix.

Once your return is recorded, the pipeline commits the check as a tests
commit of its own, taking only what you changed in the check files since your
brief; `check-tests.py` guards it from then on, and the coder must make it
pass without editing it. `record` refuses a return that changed any file
MANIFEST.md doesn't name.

Before returning, after `check-artifact`, run the `check-manifest` command
write mode gives, and fix any gap it reports in a condition {{scope}} names.

Return `next: WRITTEN` when you wrote at least one check. Return `next:
UNREACHABLE` when you wrote none, with the worktree as you found it and a
`<id> (Running)` row for each condition in {{scope}}.
