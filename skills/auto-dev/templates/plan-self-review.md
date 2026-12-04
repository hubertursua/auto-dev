<!-- auto-dev: the planner's review of its own draft, read by the planner once PLAN.md is written and never before. -->
# Review your plan

Re-read the task as if you hadn't written this plan. You are now the reader
who has to build from it and check it against the ticket and the code; what
you meant while writing it doesn't count, only what PLAN.md says.

Work through these six checks in order. When one finds a problem, fix it in
PLAN.md there and then (edit it in place), keeping the template: the plan you
return is the plan the run builds. This is one pass. Don't write a review, a
list of problems or a count anywhere; nothing reads one. An OVERSIZED plan
that stops at its size check has no steps: skip checks 3 and 4, and don't add
steps it shouldn't have.

1. **The ask, whole and no more.** Map every requirement in the ticket to a
   condition. Add a condition for a requirement that has none, and remove a
   condition the ticket doesn't ask for (scope creep). An assumption a person
   would plausibly answer the other way stays in Assumptions, written so the
   user sees the choice you made: at the post-plan gate when it is on, else in
   the PR's Assumptions to check.
2. **Conditions a test can decide.** Each condition has an Example with real
   inputs and the exact expected outcome, and an Edge. Rewrite a condition two
   implementations could both pass while one of them is wrong, and an outcome
   no test can observe ("is clean", "is fast" with no number).
3. **Grounded in the code.** Open every file, function and entry point the
   plan names, and confirm it exists and does what the plan says; don't trust
   what you remember of it. Fix a plan that builds a parallel version of
   something the repo already has, a changed interface whose callers aren't
   listed (list them, with a step for each), and a test file or test pattern
   that doesn't match how the repo tests that code.
4. **Covered both ways.** Every condition has a step that delivers it, and
   every step serves a condition; each step names the tests that prove it.
   Add what plans forget: error paths, config and migrations, permissions, the
   docs the repo keeps for this kind of change.
   Then hold each condition's tests (its Verify by line, and its rows in the
   Test plan) against what the condition says:
   - **Checked where it is seen.** A condition that describes behavior a user
     or caller of the running system sees (a page, a response, a command's
     output, a message that is sent) is not proven by a test of one function
     on its own: the parts can each pass while the route, the handler or the
     wiring between them is wrong. When its Verify by is `unit`, or every test
     planned for it is at the unit level, raise it to the most external level
     the repo's tests reach, or, when they reach no higher, say so and why on
     its Verify by line.
   - **Only what the condition states.** A planned test that asserts an
     implementation detail the condition does not state (that a named private
     function is called, an internal data shape, the order of internal steps)
     fails a correct implementation built another way, and passes a wrong one
     that keeps the detail. Make it assert the outcome the condition gives.
5. **Risk.** Look for input from users or the network, auth and access
   control, secrets, data migrations, backward compatibility and concurrency.
   For each one the change touches, the plan says how it is handled; add that
   where it doesn't. Set `Risk:` to `high` when any of them calls for it.
   Never lower the tier you wrote.
6. **Size and order.** The change fits one PR, and the steps run in an order
   where each can be built and tested before the next. Reorder steps that
   don't. If the change clearly holds several independent deliverables or
   subsystems, set the Size check to OVERSIZED as your instructions say; if it
   is only borderline, it stays FITS, with its `Borderline:` line saying why.

Then return. Your result's `next` describes PLAN.md as it stands after this
review; `record` reads the size check and the `Risk:` tier from PLAN.md.
