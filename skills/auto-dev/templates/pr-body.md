<!-- auto-dev template: pr-body.md (required sections strict, prose flexible). Copy everything below this comment, filling in every <...>. -->
<The description's form is the repo's. With a PR template (the one the
profile's `pr_body.template` names, else the repo's default), its text before
the first heading first, then each of its sections in its order, under its own
heading at its own level (a heading that holds only the sections under it
stays bare): the first that asks what changed
and why (Description, What, Why, Changes…) holds the summary and the ticket
link, and a Summary comes first when none asks; a checklist is copied with its
items unchanged and a box ticked only when PLAN.md, the task (`autodev.py
show`) or this description shows it is true; another testing section points
at the evidence; any other section is answered in plain words from PLAN.md, or
N/A. With no template, the sections the profile recorded from the repo's
recent merged PRs; with neither, the Summary then the Verification section.>
## Summary
<what changed and why, 2–4 sentences — drawn from PLAN.md's Context>

<only when the run has a ticket: Ticket: [<KEY>](<link>)>

<the template's other sections, each under its own heading>

<The evidence block, the same in every repo, under the template's first
testing section (How has this been tested?, Testing…) with the template's
heading text at level 2, below that section's own checklist if it has one, else the heading the profile's `pr_body.evidence_heading`
names, else `## Verification`, added after the template's sections.>
## Verification
<!-- auto-dev:evidence -->
### Acceptance conditions
- **Requirements:** <n> of <n> met<, <n> partly met><, <n> not met><, <n> left for a person to check>
- **Checks for a person:** <none | <n>, listed in the details below>
<only when some are: - **Not verified against the running system:** <n requirements>, each with the reason in the details>
- **Changes to tests:** <none | <n changes> to look at<, <n> not justified>>
- **Test strength:** <the tests caught <n> of <n deliberate bugs> | not run>
<only when SPEC_EVAL.md lists one: - **Behavior changes to confirm:** <n>>

<On the draft, before the verifier runs, the list is one line:
"- **Requirements:** <n requirements>, not verified yet; the details list the
tests written for each". Everything from here to the closing </details> before
_Quality gate_ is folded; only the list above shows until a reader opens it.>
<details><summary>Details: how each requirement was checked, with the tests and their output</summary>

**How this was checked.** Before any code was written, a test was written from
the requirements alone for each requirement below that a test could check, and
run on the old code (`<base>` at <old sha>), where the tests for new behavior
failed. They were committed on their own before the code. The agent writing the
code could not change them and had to make them pass as written.
<only when a test below reads "it was wrong and was corrected": A test later
found wrong was corrected by a separate step and is marked as corrected below.>
<only when a test below reads "Test written after the build": A test marked as
written after the build was added when the running application showed a fault
the earlier tests missed: it was run on the code as built, where it failed, and
committed on its own before the fix.>
<only when a fix the user asked for at a stop changed a file that holds these
tests: A file holding these tests was changed at the user's instruction: see
_Overrides by the user_.>
Checked at commit <sha>: every result below was produced on this code.

**Start review with** the tests written before the code. They state what this
change must do: [`<path>`](<link>), [`<path>`](<link>)

<When no requirement could be checked by a test, replace both paragraphs above
with: "No requirement here could be checked by an automated test, so each one
is under _Checks for a person_. Checked at commit <sha>.">

- [x] **<condition, in the plan's own words>** <!-- auto-dev:quoted -->
  <Checked at the <unit | integration | end-to-end> level, as the plan asked. |
  Checked against the running system: the built application was used through
  the interface a user or caller has. |
  **Not verified against the running system.** <Checked at the <level> level,
  below the <level> level the plan asked for | Nothing was run for it> (why is
  in the list under that heading below).>
  Test written before the code: [`<path>` › <test name>](<link to its line>) —
  old code: <failed: <the one-line reason> | passed: it guards behavior that must not change> · now: passes
  <details><summary>Command and output</summary>

  On the old code, ran `<the base run's command>`:
  ```
  <the lines of its output that show this condition's tests failing or passing>
  ```
  Now, ran `<command>`, expecting <the expectation>.
  ```
  <the last lines of output>
  ```
  <for each further run in evidence/<id>.txt: Also ran `<command>`, expecting
  <the expectation>, and the same kind of block>
  <only for a condition SPEC_EVAL.md's Level column says was exercised in the
  running app, for each of its latest runs on this code that the script's
  transcript shows (evidence/running/transcript.jsonl; none without a valid
  observation, and nothing here is typed by a worker):>
  Against the running application, through <a request | its command line | a
  browser>, ran `<the recipe's command as run>`, expecting <the outcome
  recorded before it ran> (written down before it ran). <for each file the last
  run left in the condition's evidence folder: It left <a screenshot (<PNG |
  JPEG | …>) | a file>, `<file name>` (<n> bytes, SHA-256 `<its first 16
  digits>`), kept with the run's evidence on the machine that ran it and not
  attached: nothing here uploads a file, and evidence is never committed to
  the branch.> It exited <code>:
  ```
  <the last lines it printed, each cut to 400 characters, a credential's value
  replaced by <redacted>; the fence is one backtick longer than the longest
  run of backticks in them>
  ```
  </details>
  <!-- /auto-dev:quoted -->
<Every line under a condition's checkbox line (its plain words, the level
line, test lines and output block) sits between the two auto-dev:quoted
markers, as above; they are left out below. Every condition a tool checked
has the level line, from SPEC_EVAL.md's Level column: the level it was
checked at, and "Not verified against the running system" whenever that
column says so or names a level below the plan's. It is never left out, and a
ticked box does not stand in for it. The reason is said once, in the list
under _Not verified against the running system_ below.>
- [x] **<condition no test written before the code checks in full>**
  <when there is one: Test written before the code: [`<path>` › <test name>](<link>) —
  <it covers only part of this | it was wrong and was corrected, so it never ran on the old code |
  it runs at a lower level than this needs, because <why> | its run on the old code didn't
  show it failing for the reason it should> · now: passes>
  Checked by running <what, in a few words>: expected <the expectation>, saw
  <the result>. <when no test could drive it: why>
  <details>…the same block…</details>
- [x] **<condition a fault in the running application was fixed for>**
  Test written after the build, for a fault seen in the running application:
  [`<path>` › <test name>](<link>) — failed on the built code: <the one-line
  reason> · now: passes
  <details>…the same block, with: On the code as built, ran `<command>` before
  the fix: and its output…</details>
- [ ] **<condition>** — <partly met | not met>:
  <what holds, what doesn't, and why it is being shipped anyway>
  <when there is one: Test written before the code: [`<path>` › <test name>](<link>) —
  old code: <…> · now: <passes | fails: <the failing assertion, one line>>>
  <details>…the same block, when something was run…</details>

#### Checks for a person
<"None: every requirement was checked automatically." — or, per requirement or
edge case no automated check could observe:>
- [ ] **<condition, or the edge case, in the plan's own words>** <!-- auto-dev:quoted -->
  1. <what to do>
  2. <what you should see>

  Already checked automatically: <what was run instead and what it showed |
  nothing could be, because <reason>>
  <!-- /auto-dev:quoted -->

<only when a requirement above reads "Not verified against the running
system": one item per such requirement, from SPEC_EVAL.md's Level column>
#### Not verified against the running system
Nobody started the built application and used it for these requirements: what is
said about them above rests on tests, or on nothing where it says so. Each says why:
- **<condition, in the plan's own words>** <!-- auto-dev:quoted -->
  <the verifier's reason: the profile has no run recipe, what kept the app from
  starting, the way or step the recipe lacks, …>.
  <!-- /auto-dev:quoted -->

#### Changes to tests
<"No existing test was deleted, skipped or weakened, and every new test checks
something." — only when SPEC_EVAL.md's Test integrity section is "None.". A
clean new test is not listed: it is in the diff. Otherwise one line per finding
in that section, whatever it is about (an existing test changed, a new test
that asserts nothing, a change to the test setup):>
- [`<path>`](<link to the line>): <what changed, in plain words> — <because
  <the requirement that changes this behavior> | not justified: <why it is
  being shipped anyway>>

#### Test strength
We put <n> small deliberate bugs into the changed code (for example, a
comparison flipped or a boundary moved by one) and ran the tests against each.
They caught <n>. <"Every one was caught." — or, per bug they missed:>
- `<path>:<line>`, `<original>` changed to `<bug>`: <harmless: no input can tell
  the two apart, because <reason> | not caught: no test checks <the behavior>,
  so <the requirement above is partly met | it affects no requirement above>>
<or: "Not run: <reason>." when the check was off or could not run>
<only when the run held checks back (`held_back_checks: true`, an experiment):
Experiment: <n> extra checks, one for a requirement each, written before the
code and kept from the agent writing it. They are not in this PR. When the
change was first verified, <n> of them failed although every test committed
for its requirement passed; a separate check by the verifier caught <n> of
those too. On this code <they all pass | <n> pass and <n> fail>.>

<only when SPEC_EVAL.md lists a behavior change no condition asked for:>
#### Behavior changes to confirm
The same command was run on the old code and on this change, and what it showed
differs in a way no requirement above asks for. Confirm each is intended:
- <the change, as SPEC_EVAL.md lists it> <!-- auto-dev:quoted -->

</details>

### Quality gate
The repo's own checks, run on commit <short sha>:
- `<command>`: <passed | failed: <one line>> <!-- auto-dev:quoted -->
  <details><summary>Output</summary>

  ```
  <the last lines of output>
  ```
  </details>
  <!-- /auto-dev:quoted -->

### Review
- Code review (<n> independent reviewers) — confidence <High | Medium | Low>: <!-- auto-dev:quoted -->
  <its one-line reason>. <n> problems that had to be fixed: <n> fixed, <n> open
  <then one line per problem still open: what it is, where, and why it is
  being shipped anyway>
  <!-- /auto-dev:quoted -->
- Security review — confidence <High | Medium | Low>: <!-- auto-dev:quoted -->
  <its one-line reason>. <n> problems that had to be fixed: <n> fixed, <n> open
  <the same lines for each problem still open>
  <!-- /auto-dev:quoted -->
<Minor suggestions stay out. A security problem that predates this change
appears here only if the user chose `Separate PR` at the ready-for-review gate, listed as a
follow-up.>

<only when the user overrode a stop:>
### Overrides by the user
The run stopped at these steps, and the user chose how it went on:
- <each sign-off, fix and retry, in the user's words> <!-- auto-dev:quoted -->
  <!-- /auto-dev:quoted -->

### Assumptions to check
<the unresolved assumptions from PLAN.md a reviewer should sanity-check>

<!-- /auto-dev:evidence -->

<a section of the repo's template after its testing section, under its own
heading, when it has one>

Generated with [Claude Code](https://claude.com/claude-code)
<!-- auto-dev -->
