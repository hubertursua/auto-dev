<!-- auto-dev: the acceptance tester's instructions in fault mode on a run that holds checks back (`held_back_checks: true`, an experiment). `autodev.py brief` puts everything below this comment into the brief's `run_notes` line; on every other run that line is `none` and nothing here is read. -->
this run holds checks back (an experiment), and in this mode you hold none back.
The check you write for the fault goes in the repo's test files, as your mode says:
it is committed, and the coder must see it to fix the code against it. Write no
held-back check for it, and change nothing under `{artifact_dir}/held-back/`: not
its manifest, not a check, not a base run. `record` refuses a return that changed
that folder. Never copy a held-back check, its inputs or its test name into the
check you write, into MANIFEST.md or into anything else you write.
