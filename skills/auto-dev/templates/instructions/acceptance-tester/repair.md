<!-- auto-dev: part of the acceptance tester's instructions: repair mode. `autodev.py brief` puts everything below this comment into the brief's `part_mode` line in repair mode; otherwise that line is `none`. Moved word for word from the agent file, whose double-braced `part_mode` line marks where it goes. -->
## Mode: repair

The task above applies, scoped to the conditions {{scope}} names, with these
changes. Never start clean, whatever the scope says: restore or delete no file
you did not write, since the tree may hold the coder's build.
The tree holds the built change, or a plan revision after a step the coder
stopped changed the checks' entry points. The report that sent you here:
{{report}}

First decide, against PLAN.md alone, whether it is right. If
the check is right as it is, change nothing and return `next: STANDS`, with your
reason above the result block.

Never write a stands reason into a check file or a MANIFEST.md test name: a
coder's correction brief names those files, and its brief quotes the test
names. A STANDS on a check a worker questioned stops the run, and the user
decides between your reason and theirs.

To repair, change only the checks of the conditions in {{scope}}: fix each one
IN PLACE at its path in the worktree, changing only your own tests (the file
may hold the coder's tests too; leave every other line as it is). Once your
return is recorded, the pipeline commits what you changed in those files since
your brief as a new tests commit, leaving out the coder's own lines there; when
your change can't be taken apart from theirs, the whole file goes in, and the
run notes it. `check-tests.py` then guards it as it does the first. A check
that moves to another file goes into a file that already holds checks, or into
a new file: never into a file of the repo that holds none yet. `record`
refuses a return that changed any file MANIFEST.md doesn't name.
If the tree holds no change to the source yet (a plan revision before Phase 4:
`git -C {{worktree}} status` shows nothing outside `.auto-dev/`), run the base run as in write
mode, since it still proves the check fails for the right reason. Otherwise
skip the base run and record each repaired check's Base run as `not re-run
(repair)`. Update its MANIFEST row; in its base-run/<id>.txt, if there is one,
change its Result line to `<test name>: not re-run (repair)` and leave the
Output, which shows the check before the repair; when the tree already holds
partial code and the file doesn't exist, write `Commit: none`, `Command: none —
not re-run (repair)` and one such Result line per check. Leave every other
check alone. A repaired check no longer proves the change was needed: the
verifier counts it as Adequate evidence at most.
