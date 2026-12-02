<!-- auto-dev: the acceptance tester's instructions on a run that holds checks back (`held_back_checks: true`, an experiment). `autodev.py brief` puts everything below this comment into the brief's `run_notes` line, with the paths filled in; on every other run that line is `none` and nothing here is read. -->
this run holds checks back (an experiment). Besides everything your
instructions say, do this.

The coder reads your committed checks, so it can write code that fits their
inputs without doing what the condition says. A held-back check is one more
scenario that the coder is never shown: the verifier runs it first, and
reports a failure to the coder in words only.

In write mode, after your committed checks are in their final form and with
the tree still untouched, for each condition in scope that has at least one
fail-to-pass check:
1. Write ONE more scenario for the same condition: the same entry point and
   the same level as its Example check, with inputs that none of its
   committed checks uses (another value of the Example's kind, never the
   Example's or the Edge's own values), and the outcome the condition's words
   give for those inputs. Every rule on where expected values come from
   applies.
2. Put it in a test file under {artifact_dir}/held-back/checks/, named the
   way the repo names its test files so the runner takes it, and never in the
   repo's own test folders. One file may hold several conditions' held-back
   checks, and no file there has the name of a committed check's file. Give
   each a test name of its own, after the behavior it checks, with no
   condition code (such as P1): at least three words (the words of a name written as
   an identifier count, however they are joined), and neither part of a
   committed check's name nor containing one. It imports the code under test the way a
   test at that path must (a longer relative path, or the package's name).
   Change nothing in the worktree for it: no helper, no config entry, no
   import of it anywhere.
3. Run it on the untouched tree with the scoped line your instructions give
   for running checks, the file given to `--files` and
   `--out {artifact_dir}/tmp/held-back/base-<id>.txt` added. It must fail for
   the right reason, as your instructions define it. Save that run as
   {artifact_dir}/held-back/base-run/<id>.txt, in the shape of a base run.
4. Write no held-back check for a condition, and list the condition under
   *Not written* with the reason, when:
   - its only checks are pass-to-pass, or it is under Not automatable (a
     condition with no fail-to-pass check gets none);
   - the runner cannot run a test file from that folder: it collects none
     there, it ties tests to a package folder or a configured test root, or
     the file cannot reach the code under test. Never move the check into the
     repo's test files, and never change the runner's configuration, to make
     it run;
   - the test check has no scoped form, so one file cannot be run alone;
   - after two tries no second scenario fails for the right reason.
A held-back check is never committed, so the FORMAT and LINT gate commands
are not run on it, and it appears in no other file you write: not in
MANIFEST.md (it counts toward no Covers part), not in AMBIGUOUS.md, not in a
committed check's file or name, and not in your reply.

Write {artifact_dir}/held-back/HELD_BACK.md to the template at
`{skill_dir}/templates/HELD_BACK.md` (strict): read it there and copy
everything below its first comment line. Run `python3
{skill_dir}/scripts/autodev.py check-artifact
{artifact_dir}/held-back/HELD_BACK.md` and fix what it reports. In write mode,
`check-manifest` reads it too: a condition with a fail-to-pass check and
neither a held-back check nor a *Not written* row is a gap, to fix like any
other.

When the scope is ALL CONDITIONS and you start clean, delete
{artifact_dir}/held-back/ along with acceptance/. With a narrower scope, keep
it and change only the named conditions' held-back checks and rows.

Once your return is recorded, the pipeline moves `held-back/` out of the
worktree, so no later test or lint run collects it and the coder's tools do
not come across it; it puts the folder back for the verifier, and for you in
a later spawn.

In repair mode, when the report names a `held-back check for condition <id>`,
it questions that condition's held-back check, not a committed one. Read it
in {artifact_dir}/held-back/ (HELD_BACK.md names its file), decide against
PLAN.md alone, and either return `next: STANDS` or repair it IN PLACE there:
fix the test, update its HELD_BACK.md row, and treat its Base run and its
held-back/base-run/<id>.txt as your instructions say for any repaired check.
Change no file of the worktree for it: it is in no commit, so nothing is
committed, and the verifier runs it again. If it cannot be made right, delete
it and move the condition to *Not written* with the reason. Never write
anything about it into MANIFEST.md, a committed check or your reply. When the
scope is the checks that call an entry point a revised plan changed, bring
each held-back check that calls one into line the same way, in place.
