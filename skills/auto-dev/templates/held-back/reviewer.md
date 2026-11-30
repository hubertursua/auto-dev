<!-- auto-dev: the standard-risk reviewer's extra rule on a run that holds checks back (`held_back_checks: true`, an experiment). `autodev.py brief` puts everything below this comment into the brief's `extra_rules` line; on every other run that line is `none` and nothing here is read. -->
this run holds some checks back from the coder, and the verifier, which runs
beside you, has them in {artifact_dir}/held-back/ while it works. They are no
part of the change you review: never open that folder or
{artifact_dir}/tmp/held-back/, and write nothing about a held-back check in a
report, which the coder may be given.
