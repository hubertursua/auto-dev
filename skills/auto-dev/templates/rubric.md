<!-- auto-dev: the review rubric, read by the reviewer. -->
# The review rubric

### Before you report a finding

A short list of real defects is worth more than a long list of guesses. Each
finding that doesn't hold costs a correction round, and most findings that
don't hold are claims about code the reviewer never read.
Zero findings is a correct result for a clean change, once you have tried to
break it.

**Read before you judge.** Read each changed file in full as the scope has it,
not only its hunks, and the binding rules (the repo's CLAUDE.md or AGENTS.md,
CONTRIBUTING and coding-guideline docs, and the security directives
`profile.md` names). Read
the docs, comments and PLAN.md text the change touches: behavior they describe
as intended is not a defect. A comment this change adds is the exception: it is
the author's claim, to check like the code. Behavior PLAN.md asks for that you
think is wrong is a spec problem, not a finding, unless the coder changed or
added that condition during the build (_The coder's contract changes_, below).

**Verify every finding.** Before you report a finding, and before you keep
one as its judge:

1. **Read what the claim depends on.** Every function, method or command it
   relies on: its definition, every branch, and its declared types or
   signature. Never guess a return value, an error it raises, a default or a
   retry: read it.
2. **Find the layer that may already handle it.** Input validation, the
   framework's or a middleware's guards, the type system, a schema or database
   constraint, an early return, the callers. Grep for every caller. For a
   tests finding, this layer is the test suite: search it for the case
   (another test file, a parameterized or table-driven case, an acceptance
   check) before you call the case untested.
3. **Ask the repo, not your memory.** Check what the repo can answer: the code
   itself (an option is often set where the code builds the object, not in a
   config file), `git log`, the source of a dependency the repo vendors or has
   installed, and schema or interface definitions. Never assume how a library
   or service behaves when the repo shows it.
4. **Name a path that real use takes.** The trigger path starts where normal
   use starts: a real caller, a request, the command as users run it, a file
   the code really reads. A finding that only old data, a hand edit or an
   impossible state can reach is not a finding: leave it out (in
   JUDGMENT.md, `Holds: no`).
5. **Try to prove it wrong.** If you can, or if you still aren't sure, leave
   it out (in JUDGMENT.md, `Holds: no`). A security finding is the one exception:
   one you can't prove wrong but can't trace either is Low (_Security
   findings_, below), listed as advisory rather than left out.

A finding's `path:line` is a line that exists in the file as the scope has it:
open the file to confirm it. A performance finding shows its cost from the code
(a query inside a loop over every row, a whole file read for each item); "may
be slow" or "profile it to be sure" is not a finding.

**A required change you checked.** The reviewer checks a finding's `Required
change` as it checks the finding. Every name it uses (a function, file,
option, key or command) must exist: grep for it. It must not add a failure the code doesn't
have now: a new error raised, a case left unhandled, a crash on input the code
handles today. When you can't check a fix, say what must hold and where,
without code.

### Code review findings

**Category.** Only four categories can ever be must-fix:

- **Correctness:** wrong output, a crash, data loss, a race, or a broken edge
  case or error path.
- **Tests:** a changed behavior with no test, a test that cannot fail, or a test
  that misses the case the change is about.
- **Evidence** (`evidence`): SPEC_EVAL.md, the coder's evidence, says a
  condition holds and what it cites doesn't show it (_The coder's evidence_,
  below). It goes to the coder, who produces the evidence or fixes the code.
- **Contract** (`contract`): an acceptance check or a PLAN.md condition is
  wrong for the task: a check asserts what its condition doesn't say, or
  can't fail when the condition is unmet, or the coder changed the contract
  in a way that doesn't hold (_The coder's contract changes_, below). It goes
  to the coder, who changes it, or puts back its own change.

**A test gap is the whole class.** A tests finding is about one changed
behavior, and it lists every case of that behavior no test exercises, not just
the first one found: each configuration value or option the behavior reads
that no test varies, each boundary, each error path and the message it
produces, and each value the plan says must fail closed. For a payout cap, say:
a cap above the default, the refusal message under that cap, and each missing
value the plan says must be refused, not one of them per finding. Only cases a
real caller can reach count (the trigger path rule, below), and the list holds
the separate cases, not their combinations. Tests findings about the same
changed behavior are merged into one, and its `Test:` and
`Required change:` lines ask for the whole class in one correction: they
describe the kind of case, as `templates/corrections.md` says, not the list
case by case. A tests finding is `fixed` only when every reachable case of
the kind its `Test:` line describes has a test.

A finding that breaks a binding rule (the repo's CLAUDE.md or AGENTS.md,
CONTRIBUTING and coding-guideline docs, and the security directives
`profile.md` names) is **correctness**, not conventions, so it can be
must-fix: cite the rule (file and line) and the code that breaks it
(`file:line`).

Scope, performance, design, conventions and style findings are **advisory**,
whatever their severity. Security findings are judged by their own table
(_Security findings_, below).

**Origin.** A finding blocks only if this change introduced it: it sits in
lines the change adds or modifies, or the change causes it (for example, a new
caller that breaks an old function's assumption). A problem in code the change
didn't touch is **pre-existing**: list it (CODE_REVIEW.md's `## Pre-existing`
section), and the ready-for-review gate shows it to the user. It is never
must-fix and never starts a correction, however severe.

**Evidence: a trigger path.** A must-fix finding names a specific input or
sequence, starting from a real caller or entry point (`file:line`), that leads
to the failure. For a test finding, it names the changed behavior (`file:line`)
and the kind of input no test exercises; the list of those inputs goes in
the `Judge:` line, which the coder's entry leaves out. "This could fail" with
no path is **noise**.
The reviewer confirms each path by reading the code itself, after /code-review's
own verification kept the finding. A path it cannot confirm makes the finding
noise. For a merged tests finding, it traces each case, drops a case it cannot
confirm, and adds a reachable case it finds while tracing.

**Verdict and confidence:**

| Verdict | Confidence | Rule |
|---|---|---|
| **must-fix** | **Medium** | A must-fix category, and the reviewer confirmed the trigger path |
| **advisory** | **Low** | An advisory category |
| **noise** | — | It does not hold: the path fails, the code already handles it, or /code-review misread the code. The reason is recorded |
| **pre-existing** | — | On code this change didn't touch, and not a security issue. Listed for the user; never must-fix |

### The coder's evidence

The coder verified its own change and wrote SPEC_EVAL.md: a verdict, an
evidence tier and a level per PLAN.md condition, with what it ran under
`evidence/`. It is a claim by the change's author, to check like the code.
Read each row against PLAN.md's condition, the diff, the acceptance checks
MANIFEST.md names and the files the row cites, and re-run a check or two whose
result decides a verdict; never the whole verification. An `evidence`
finding's trigger path names the condition, the row's claim and what the
files or your run show instead. Raise one when:

- a check or run the row cites doesn't test what the condition states: a wrong
  implementation would pass it too (it checks that a call succeeds, not the
  result the condition gives; it runs another case than the Example or Edge);
- the tier is above what ran: Strong without each of its parts (the checks
  passing, their base runs matching their kind, the Example and Edge both
  covered, no check below Verify by), Adequate resting on a run no file under
  `evidence/` records, or a Level above the lowest of the condition's checks;
- a mutant survived on a line a condition depends on and the row is `met`, or
  the Mutation table judges a survivor Equivalent with no reason a reader can
  check;
- a row's Level is `running system` and `evidence/running/transcript.jsonl`
  holds no `app do` run for that condition, or one whose output contradicts
  the row;
- an integrity finding is judged Justified with no condition that changes the
  behavior, or a test the change weakened isn't listed at all;
- your re-run of a check gives another result than the row says.

An integrity finding SPEC_EVAL.md's Test integrity section leaves judged
Unjustified (a test deleted, skipped or weakened with no condition that asks
for it) is a **tests** must-fix finding on that test, whatever the coder
wrote: the test is restored or strengthened. A row SPEC_EVAL.md itself leaves
`unmet` or `partial` is not an evidence finding: the code fails the condition,
which is a **correctness** finding on that code. Evidence
that is honest about what it couldn't show (a level marked not verified
against the running system, with its reason; a `manual` condition with what a
person must check) is no finding.

### The coder's contract changes

The coder may change the contract when the build shows it wrong; so may a
plan revision, and the user through the fixer. Nothing refuses a change: the
run seals a copy of the contract when the checks are committed, lists every
difference from it (a condition changed, added or removed, PLAN.md's
other condition lines, Context or Assumptions changed, a sealed file
changed, added, removed or moved, a MANIFEST.md row, `Risk:` or `Review
effort:` lowered) with the reasons given for it as it is now, and the
reviewer enforces it. Read the whole diff the brief names, not only its
bounded list.
Judge each as a reader who didn't write the code, against the ticket and the
plan the user approved. It is a **contract** finding, must-fix, when:

- no reason is given for it as it is now (an earlier reason covers only
  the change it was given for);
- a check is made weaker than what its condition asks: a wrong
  implementation of the condition would now pass it (an assertion loosened
  or dropped, the Example's or Edge's values swapped for easier ones, a
  case removed, a mock or a skip added);
- a condition was changed to fit the code rather than the ask: the ticket or
  the plan's Context still asks for what the old words said, and nothing the
  build found shows it can't or shouldn't be done;
- an approved condition was removed, or `Risk:` or `Review effort:` lowered;
- an addition is outside the task's scope: the ticket doesn't ask for it and
  the change doesn't need it;
- something the user changed or put back through the fixer (the brief's
  kept items) was changed again.

What the user changed through the fixer is theirs, and never a finding in
itself. Its trigger path names the change, its reasons, and what in the
ticket, the plan or the code shows it doesn't hold. A change whose reason
holds is no finding: the ready-for-review gate shows it to the user, who
accepts it or has it put back.

### Security findings

| Origin | Confidence | Verdict |
|---|---|---|
| Introduced by this change | **High:** a clear path from untrusted input (a request, a file, a message, anything an outside party controls) to the exploit | **must-fix**, once the reviewer confirms it |
| Introduced by this change | **Medium:** the path exists but depends on a configuration or an assumption, which the finding names | **must-fix**, once the reviewer confirms it |
| Introduced by this change | **Low:** speculative, with no traced path | **advisory** |
| Pre-existing | High or Medium, confirmed by the reviewer | **for the user:** shown at the ready-for-review gate. It never blocks on its own |
| Pre-existing | Low | **advisory**, listed in the report only |

A High or Medium finding the reviewer refutes becomes **advisory**, with the reason
recorded.

### Overall report confidence

Each report's header carries one overall line. It tells the user how much the
report's silence is worth.

| Report | High | Medium | Low |
|---|---|---|---|
| **Code review** | Never: one reviewer's report is Medium at best | The reviewer finished and covered the scope | Some files were only partly covered, or the reviewer could not finish |
| **Security review** | The reviewer finished, the whole change was covered (a correction's focused re-check counts when earlier runs covered the rest), and every High or Medium finding was verified | Some files were only partly covered, or a verification could not run | The reviewer could not finish |

A **Low** overall confidence is a warning at the ready-for-review gate, never a clean pass.
The summary says what failed.
