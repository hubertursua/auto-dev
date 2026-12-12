---
name: auto-dev
description: >-
  Carries one coding task from a ticket, idea or spec to a reviewed pull
  request: understand it, agree the plan with the user through a short brief,
  build it with tests, review it, open the PR and get CI green. Use when the
  user wants a whole feature or fix taken all the way to a PR ("auto-dev this",
  "auto-dev: …", "take it all the way to a PR", "pick up JIRA-1234 and ship
  it", "from ticket to PR"), however small, and to pick up such a task where an
  earlier session left it ("auto-dev continue"). Not for one slice of the
  work, such as fixing one test, critiquing a plan or explaining code.
---

# auto-dev

Take the task you were given to a pull request a teammate would be glad to
review: it does what the user meant, nothing more, is tested, reviewed, and
green in CI. The user stays in charge of two decisions, the plan and the merge,
and you handle everything between them.

## 1. Understand the task

Read the task. If it names a ticket (a Jira key, an issue number) and a tool
for it is at hand, such as a Jira or GitHub connector or `gh`, read the ticket
there; otherwise ask the user to paste it. Then read the code it touches: the
modules involved, their callers, the tests around them, and the repo's own
guidance (CLAUDE.md, CONTRIBUTING, the README). Look for every caller of what
you will change, not only the one the task names: a change that breaks a
second caller is the most common way a correct-looking PR goes wrong.

Find out how the repo checks its work: the commands its CLAUDE.md gives for
lint, type-check, format and test, and whatever else its CI configuration runs.
Those commands are the repo's definition of done, so you will run the same
ones before you push.

## 2. Agree the plan

Write the plan for yourself, then a brief of it for the user, and ask them to
approve it before you change any code. They decide what gets built; catching a
misunderstanding here costs a minute, catching it in review costs the whole
build.

Both live in `.auto-dev/` at the root of your working tree: `PLAN.md` and
`BRIEF.md`. A later session finds them there. Keep the folder out of commits,
and out of `git status`, with a `.gitignore` inside it that holds the single
line `*`: it ignores the folder's files and itself. A formatter or linter that
doesn't read that `.gitignore` may flag your files there; CI never sees them,
so that failure isn't your change's: mention it in your hand-over. Leave the
repo's own ignore files alone, and files under `.git/` too (Claude Code refuses
edits there as sensitive).

`PLAN.md` starts with the task and the branch you will work on. A plan already
there for another task or branch belongs to earlier work: replace it.

**The plan** (`.auto-dev/PLAN.md`) is as thorough as the task needs: each
behavior to deliver as something a person could observe, with an example and
the edge case most likely to be got wrong; what you will change and what you
will leave alone; the approach; the tests. It is your working document.

**The brief** (`.auto-dev/BRIEF.md`) is for a busy reader deciding whether the
plan is sound. Give them what they need to approve or reject it, and nothing
they would not change their answer over. Size it to the task: a one-line fix
gets an item or two.

Write it as a document, not as a message to the user: a heading for each
part, short items rather than paragraphs, and a neutral voice that states
the plan ("Renamed pages keep redirecting from the old link"), not one that
talks to the reader ("I understood that you want…"). Give each item a label,
its part's letter and a number, so the user can answer by label ("B1: use the
other option"). The parts come in this order, so that what is most likely to
be wrong comes first. Fill each `<…>`; a part holds as many items as it needs,
and the wording around the placeholders is a guide, not a form:

```markdown
# Brief: <the task in a few words>

## A. Understanding
- A1. <one outcome the request asks for, in the user's words rather than code
  names>
- A2. <the next one: one item per outcome>

## B. Decisions to confirm
- B1. <a choice that changes behavior, or a second reasonable reading of the
  request>: <the recommended option>. Alternative: <the other option>.

## C. Changes
- C1. <where a change shows, with one concrete example>
- C2. <the next change>
- C3. Unchanged: <what the user might wonder about, and that stays as it is>

## D. Risks
- D1. <what could break>; covered by <the test that shows it doesn't>.
```

A says what the user gets; C says where it shows in the product. On a
one-line fix they may say the same thing: then leave C out. Leave out any part
with nothing in it, and keep the other parts' letters as above.

Put a choice where the user will see it as one. If the request can reasonably
be read two ways and the two would build different things, that is a B item,
the readings as its options, even when the code leans one way: say what in
the code leans, and recommend. Don't set the other reading aside in A; the one
exception is a contradiction, below. Code that merely makes one reading
easier, or has no place for the other yet, leans; it doesn't contradict.

In the same way, an "Unchanged" item lists only what the user would expect to
stay as it is. When something you would leave as it is is a place the user
would expect to show the new behavior (a search index or a sitemap that would
still list the old link), make it a B item: recommend updating it, unless the
request or the code says to leave it, with leaving it as the alternative. If
the code or the docs say it must show the change, that is a contradiction
(below), not a B item.

Labels never move. When you revise the brief, every item keeps its label,
changed ones included; a new item takes the next unused number in its part,
even where it would read better earlier in the list. An item changed so far
that it says something else (another risk, another decision) is a new item
with a new label, not a rewrite of the old one; mark the old one `Removed:
replaced by <new label>`. Keep a removed item's label in place, as `- D2.
Removed: <why>`, and never give it to another item; a part whose items were
all removed keeps its heading and its Removed lines. That way the user's
earlier answers still point at the right items.

Implementation steps, file lists and test lists stay in the plan. Mention the
approach only when choosing it is itself a decision the user should make.

**When the code or the docs contradict the literal reading of the request,**
recommend the reading that resolves the contradiction, and make it an A item
(A1 in a first brief; on a revision, the next unused A number): the
contradiction, the reading you recommend, and the literal reading as the
alternative the user can pick by answering that item. Don't repeat it in B.
Planning the literal reading while noting the conflict leaves the user to spot
it.

Show the brief in your message as it is in the file, word for word, so what the
user approves is what the file says. Say the full plan is in
`.auto-dev/PLAN.md`, and ask the user to approve it or say what to change, by
label. Then stop and wait. If they ask for changes, revise both and ask again.
When they approve, add a line under the task and branch in `PLAN.md`:
`Approved by the user.` That line is how a later session knows the plan was
agreed.

Skip this stop only when the user said so: in the request ("no need to check
the plan with me") or in the repo's CLAUDE.md. Then write the plan and the
brief anyway, note `Approval skipped: <where the user said so>` in `PLAN.md`,
and go on.

## 3. Build it

Work on a new branch (the user or the environment may name it). Build the
change the way the codebase already does things: match its structure, naming,
error handling and comment style.

Test each behavior in the plan with a test that would fail if the behavior
broke, including its edge case. Keep existing tests honest: change, skip or
delete one only when the task changes the behavior it checks, and say why in
the PR.

**Stay in scope.** If you find a bug or a cleanup outside the task, don't fix
it in this PR: list it under *Follow-ups* in the PR description. A PR that does
one thing can be reviewed quickly and reverted cleanly. The exception is a
problem that blocks the task; then fix it and say so.

Before you push, run the repo's checks (step 1) and fix what they report. A
check that also fails on the untouched base branch isn't yours to fix: leave it
and say so in the PR.

## 4. Open the PR and get CI green

Commit, push your branch, and open the pull request as a **draft**, against the
base branch you were given (the repo's default branch if none). If the user
asked for no PR, or there is no remote to push to, commit on your branch, skip
the rest of this step and go on to the review. The description says:

- what changed and why, in a few sentences;
- for each behavior in the plan, the test that shows it;
- any existing test you changed, skipped or removed, and why;
- *Follow-ups*: anything you noticed and left out of scope.

Watch CI on the PR until it finishes. If it fails, read the failing job's logs,
fix what your change caused, and push again. A failure your change didn't cause
(a flaky test, the runner, a missing secret) is the user's call: describe it in
the PR, leave the PR a draft, and go on to the review and the hand-over.

## 5. Review it

Before you hand over, review the change with fresh eyes, whether or not there
is a PR: run `/code-review` on the branch's diff, and `/security-review` as
well when the change touches input handling, authentication, secrets or data
access. If those commands aren't available, review the diff yourself or with a
fresh subagent, against the plan and the repo's conventions. Fix the findings
you agree with and run the repo's checks again. If a fix changes something the
plan or the brief states, update both, the brief item under its label, and say
so in the hand-over, so the files stay true for a later session. If there is a
PR, push and watch CI again. For each finding you don't fix, note why; the user
sees those notes in the hand-over.

## 6. Hand it over

When the review is done, tell the user where the work stands: what it does,
the branch and its commits, and, if there is a PR, the PR and CI's state (and
any failure your change didn't cause); the review findings you left and why;
and anything from *Follow-ups* worth their attention. If there is a PR and CI
is green, ask whether to mark it ready for review, and mark it ready when they
say yes. Keep it a draft while CI is red or still running: a reviewer's first
look should be at a change that passes.

Never merge the PR: the user merges. Never force-push, and push only your own
branch, because others build on the history of every other branch.

## Picking up later

When a session starts on a task already under way (the user says "auto-dev
continue", or `.auto-dev/PLAN.md` names the current branch), read the plan and
the brief, the branch's commits and the PR's state if there is one (CI, review
comments), and
carry on from the first step that isn't finished. Say in one line where you
are picking up. A plan without its `Approved by the user.` or `Approval
skipped:` line hasn't been agreed: show the brief again and wait.

Review comments on the PR, from people with write access to the repo, are part
of the work once the user asks you to handle them: read them with `gh`, fix
what they ask for or answer why not, and run the repo's checks before you push.

## Working well

- You can use subagents when they help: to explore a large area in parallel,
  or to keep a long log out of your context. You don't have to.
- If the task is too big for one reviewable PR, say so in the brief, as a B
  item, and propose how to split it.
- If something in the environment gets in your way (a command refused, a
  credential missing, a tool failing without an error), say what happened in
  your hand-over, so it can be fixed.
