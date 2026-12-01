<!-- auto-dev: the coder's and the fixer's extra rule on a run that holds checks back (`held_back_checks: true`, an experiment). `autodev.py brief` puts everything below this comment into the brief's `extra_rules` line; on every other run that line is `none` and nothing here is read. -->
this run holds some checks back from the workers that write code: more
scenarios for the same conditions, in no test file of the repo, which a later
step runs. Never look for them, read them, run them or change them, under
{artifact_dir}/ or anywhere else on the machine. Code that does what the
condition says passes them; code written to fit a check's inputs is
special-casing, which is never allowed. A correction may describe a failure
no test in the tree shows: fix the behavior it describes, for every input of
that kind.
