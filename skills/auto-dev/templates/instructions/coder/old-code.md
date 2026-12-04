<!-- auto-dev: part of the coder's instructions (_Verify your work_): step 7's runs on the old code. `autodev.py brief` puts everything below this comment into the brief's `part_old_code` line when the run allows runs on the old code (`old_code_runs`); otherwise that line is `none`. Moved from the verifier's instructions when the coder took over its work (6.0), word for word where the rule still applies; the coder's agent file's double-braced `part_old_code` line marks where it goes. -->
   The copy isolates files, never the environment: the
   profile's setup and your probe run there as they run in the worktree, with
   the same env files, so what they write outside the copy lands on the same
   resource the worktree uses. So also run none, whatever that line says,
   when profile.md's setup commands or the probe write to a shared service (a
   database both trees would reach, a queue, a container or server they
   start, a cache or install outside the folder), and always when
   evidence/changes.diff changes what setup does to shared state (a schema or
   data migration, a seed script): setup from the old code would then undo or
   disturb what the worktree's tests rely on. In each of these cases the
   section below says `Not checked: <reason>`, and nothing else in this
   paragraph applies.
   `run` is the one way to the old code, so make each
   picked probe a run of one of the profile's commands (`autodev.py run`, with
   the probe's file under {{artifact_dir}}/tmp/probes/ given to `--files`, a
   test ID to `--tests`, or arguments after `--`). Then run it again exactly
   as you ran it on the new code, with `--old-code` and `--out` added and that
   Bash call's timeout set to 300000 ms:
     python3 {{skill_dir}}/scripts/autodev.py run test --dir {{artifact_dir}} --old-code --files <the probe's files> --out {{artifact_dir}}/evidence/old-code/<id>.txt
   (`run gate <n>` for another check; `path-<k>.txt` for a probe of a path no
   condition names). It copies CUT to a throwaway folder outside the
   worktree, with your probe files at the same path, runs the profile's setup
   there, runs the command, and removes the copy. Never reach the old code
   any other way: no `git checkout`, `git stash` or `git worktree` in the
   worktree, which holds your change. It takes longer than the
   run on the new code did, since the copy is set up first; when the Bash tool
   moves it to the background, wait for it with `run wait`, as the rule at the
   top says. It prints one token:
   - `PASSED` or `FAILED`: the command ran on the old code. Read
     the file `--out` names and compare what it shows with what the new code
     showed for the same probe. A run whose output shows the old code lacks
     what the probe calls (the entry point absent, a compile error that names
     it) could not run: it is not a difference.
   - `TIMED_OUT` (exit 3): `could not run: too slow`, never a difference. The
     copy starts cold (nothing built or cached, where the worktree is warm),
     and the command gets 120 seconds there by default. Run it once more with
     a longer `--timeout <seconds>` when the probe is worth it; else leave it.
   - `OLD_CODE_NOT_RUN` (exit 5): the old code could not run it; the message
     gives the reason (a file the old code lacks, a setup command failing or
     too slow, the copy not made). That is expected wherever the probe needs
     something the change adds, and is never a finding.
   - `ERROR:` naming a mutation run (an earlier pass's, still going or
     leaving files to put back): wait for it with `mutants wait`, then run
     it again. Your own step 8 comes after every run on the old code has
     printed its result, so this stage's never overlaps one.
   - Any other exit 2 (`ERROR:`): fix the arguments and run it once more; if
     it is refused again, the probe was not run on the old code.
   Add one line to the probe's group, after its Result line:
     Old code: <same | differs: <what the old code did> → <what the new code does> | could not run: <reason>>
   Then judge each difference, as you judge an integrity finding:
   - A condition asks for it (the behavior is what that condition changes):
     expected. Nothing more to write.
   - It contradicts a condition, or what a condition's pass-to-pass check
     guards (behavior the plan says must stay): the code is wrong. Fix it and
     start again at step 1; one you can't fix leaves that condition `unmet`,
     with the difference as its evidence.
   - No condition asks for it and none forbids it: it is not yours to rule
     on. List it in SPEC_EVAL.md under *Behavior changes no condition asked
     for*, one `- ` line in plain words with no condition ID: what was run,
     what the old code did, what the new code does. It changes no verdict:
     the user confirms it at the ready-for-review gate, and the PR
     description lists it.
   With no such difference, that section says `None: <k> probes ran on the
   old code and behaved the same.`; when no probe could run there, `Not
   checked: <why>`.
