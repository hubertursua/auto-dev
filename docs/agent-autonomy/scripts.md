# auto-dev 6.0 restriction inventory: scripts and orchestrator rules

> The suggestions below were written before the decisions. Where they differ
> (moving `.auto-dev/` out of the worktree, a permission hook), [PLAN.md](PLAN.md)'s
> Decisions override them.

Branch `feat/release-6-0-0`. Paths are relative to the repo root;
`next` = `skills/auto-dev/scripts/lib/cmd_next.py`, `work` =
`skills/auto-dev/scripts/lib/cmd_work.py`, `setup` = `lib/cmd_setup.py`.

Categories: **safety** · **evidence** (evidence integrity) · **contract** (user
owns scope/conditions) · **mechanical** (tool/permission limit) · **context**
(context economy) · **bureaucracy** (a capable worker could have fixed it).

The options a stop offers come from `stop(... retry=, signoff=, no_signoff=)`
(`next`:507) and `ask_at_stop` (`next`:759): every stop with `retry` asks
"type a fix (fixer) / I fixed it myself (retry) / [Sign off] / Talk / Leave".
Below, **R** = retry offered, **S** = sign-off offered, **F** = typed fix
(fixer) offered (always with R), **—** = no question (report only).

---

## 1. Stops (`stop(` / `exhausted(`), 51 total

### 1a. In `cmd_next.py`

| # | file:line | Condition | Gist | Opts | Worker could resolve? | Cat | Suggestion |
|---|---|---|---|---|---|---|---|
| S1 | next:691/699 (called 1654, 2707) | no budget round left (plan revision, or any correction except a review pass before ready) — tables #11 | "iteration budget is used up (4 rounds)… run `budget raise --by <n>`" | — (orchestrator may raise only on a number the user types) | No (cost is the user's), but the *form* is friction | contract | **relax**: default budget 6; make it a normal AskUserQuestion with "+1 / +2 / +3 rounds / stop" options, not a dead-end report |
| S2 | next:962 | `Fail` inside a step (`next` couldn't take it) | "a broken artifact or an auto-dev bug" | — | Sometimes (artifact a worker wrote) | mechanical | **relax**: when the exception names a worker-written artifact, re-brief that worker with the error as `previous_issues` instead of stopping |
| S3 | next:1016 | setup step raised | "nothing more was created" | — | No | mechanical | keep |
| S4 | next:1222 | planner OVERSIZED — #5 | planner's reasons + split lines | R, S(=FITS), F | No (scope is the user's) | contract | **replace** with a gate (exit 5): "Build as one PR / Build slice 1 of the split / Stop"; it is a decision, not a failure |
| S5 | next:1229 | gate answered Stop or Hold — #19 | "the run is stopped/held" | — | No | contract | keep |
| S6 | next:1338 | capped worker (coder 150, tester 120 turns) ended with no result file twice — #7 | "may be running out of turns… edits still in worktree" | R(lift), F | Yes, usually (resume the same agent) | mechanical | **relax**: first `SendMessage` the same agent "write your result now"; raise/remove `maxTurns`; stop only on a third miss |
| S7 | next:1419 | brief sent `MAX_EMITS`=3 times, never an accepted result (refusals or no file) — #7 | "spawned 3 times and never left a result `next` accepts" | R(lift), F | Yes — almost always form refusals (see §2) | bureaucracy | **relax**: derive counts/tokens from artifacts (§2) so few refusals remain; then keep 3 |
| S8 | next:1484 (`not_ok`) | a worker returned blocked/failed twice running — #6 | "stopped on purpose / failed twice running" | R(lift), F | Often (blocked on a permission form, or a step the planner could settle) | bureaucracy | **relax**: second `blocked` → if reason is a person's denial, stop; else route the reason to the planner (or fixer with the worker's own words) once before asking |
| S9 | next:1515 | Phase 1 setup command failed — #3 | "fix the cause, then `auto-dev continue`" | — | Sometimes (missing install step) | mechanical | keep; consider letting the profiler retry a setup command once with a fix |
| S10 | next:1705 | tester still finds a condition ambiguous after the planner chose a reading — #22 | "both readings… planner's choice" | R, F (no S: "a check of an ambiguous condition tests a guess") | Yes: the planner already decided | bureaucracy | **remove**: the planner's reading binds; tester writes to it and the choice appears as a D-item at the ready gate |
| S11 | next:1727 | check-manifest still finds gaps after the tester's one more go — #22 | "each gap" | R, F (no S) | Mostly | evidence | **relax**: second go may close a gap with a `Not automatable` row + reason; stop only if a condition still has neither |
| S12 | next:1776 | `commit-tests` refused | "acceptance checks could not be committed" | R, F | Rarely | mechanical | keep |
| S13 | next:1856 | a gate's summary builder failed | "gate's checks failed, can't be asked" | R, F | No | mechanical | keep |
| S14 | next:2172 | quality gate red again after the coder's one correction — #9 (**the prettier/`.auto-dev/` case**) | "still red after the coder's correction; never ship a red build" | R(gate), S(failing reports), F | **Yes** when the failure is out of the change's scope (scratch files, pre-existing failures, tool config) — the coder is forbidden to touch those (agents/coder.md:125-129) | bureaucracy (guarding a safety rule) | **relax** (top-3): (a) move scratch out of the worktree (see Top 10 #1); (b) baseline the gate on the base commit and treat identical pre-existing failures as non-blocking, named in the PR; (c) allow a second coder correction, and let the coder edit a tool's ignore/config entry as a recorded deviation |
| S15 | next:2200 (`ask_gate`, `GATE_ASKS`=3) | gate asked 3× on one tree, no run recorded — #9 | "never finished (longer than a command may run)" | R(gate), F (no S) | Yes (run it detached) | mechanical | **replace**: `quality-gate` detaches itself and is awaited with a `wait` subcommand like `run wait`, so "never finished" can't happen |
| S16 | next:2248 | coder BLOCKED again after the planner's decision in the same change — #22 | "steps it stopped + planner's decision" | R, F (no S) | Often | bureaucracy | **relax**: planner gets a second decision with the coder's new reason; the planner's decision binds (coder builds it, records a deviation) |
| S17 | next:2258 | planner returned SPEC_IMPOSSIBLE — #8 | "spec impossible as written" | R, F (no S) | No | contract | keep |
| S18 | next:2337 (`spec_stop`; called 2932, 3018, 3971) | verifier/reviewer/judge/security/triager reported `spec_problems` — #20 | "a worker found PLAN.md wrong… workers never change the spec" | R, S(keep as written), F | No for the decision; but the run needn't halt | contract | **relax**: don't halt mid-pass; carry each item to the ready-for-review gate as a D-item (the run continues judging against the plan as written). Halt only when it blocks verification entirely |
| S19 | next:2362 (`disputed_stop`) | tester ruled a questioned check STANDS — #21 | "both sides; workers never settle it" | R, S(keep check), F | Tester already ruled | contract | **relax**: STANDS stands by default (it is the independent, pre-code test); disagreement is a D-item at the ready gate, not a stop |
| S20 | next:2901 | no code reviewer wrote a usable report, twice — #13 | "panel produced nothing" | R, F (no S) | Partly | mechanical | **relax**: fall back to the standard-risk solo reviewer before stopping |
| S21 | next:2966 | verifier returned MUTATION_LEFT_CHANGES — #10 | "tree may not be the code that was built" | R, F (no S) | Script could restore | safety | **relax**: restore from the mutation backup / tree snapshot automatically, re-run the verifier; stop only if the restore can't prove a clean tree |
| S22 | next:2991 (`failed_twice`) | pass's verifier/reviewer not ok twice — #13 | "did not return ok twice running" | R(lift), F | Often | mechanical | same as S8 |
| S23 | next:3249 | a re-voter gave no usable vote twice | "lone findings stay pending" | R(lift), F (no S) | n/a — nothing to fix | bureaucracy | **remove**: a missing vote is an abstention; the lone finding stays advisory |
| S24 | next:3301 (`must_fix`) | a review correction "changed nothing" | "still open; verified commit unchanged" | R(reopen), S(drop; not for security), F | Often (a fresh coder, or the reviewer was wrong) | bureaucracy | **relax**: non-security open findings go to the ready gate as known-open (already where a sign-off would put them); security stays a stop |
| S25 | next:3592 (`stale_twice`) | a report stale again right after its own re-run — #12 | "something rewrites the code on every run" | R(lift), F (no S) | Rarely | mechanical | keep |
| S26 | next:3616 (`app_left_stop`) | files the running app left in the worktree before a commit — #14 | "delete or local-exclude them; fix the recipe" | R(lift), F (no S) | **Yes** (they are known not to be the change) | bureaucracy | **replace**: move them to `.auto-dev/tmp/app-left/` (backup) and add to `.git/info/exclude`, report it, continue |
| S27 | next:3637 | `commit` failed — #14 | "what commit printed; nothing pushed" | R(clear), F | Sometimes (hook failed) | mechanical | keep; let the coder fix a failing pre-commit hook once |
| S28 | next:3646 | nothing to commit — #14 | "no change outside .auto-dev/" | R, F (no S) | No | contract | keep |
| S29 | next:3703 | running-app evidence changed between generate and publish, twice | "something rewrites evidence/running/" | R(lift), F (no S) | No | mechanical | keep |
| S30 | next:3730 | `pr publish` refused (not a WRITE line) | "what it found; edit and continue" | R(lift), F (no S) | **Yes** (orchestrator rewrites pr-write.md) | bureaucracy | **relax**: one more write pass for any lint problem in the sections the orchestrator writes; stop only for evidence problems or GitHub refusing |
| S31 | next:3807 (`evidence_stop`) | SPEC_EVAL says "running system", evidence missing/changed/other code | "never edit evidence/running/" | R(sets verifier aside), S only after a retry failed again | Partly (verifier re-run) | evidence | **relax**: do the first retry automatically (re-run the verifier); ask only if it fails again (sign-off then offered) |
| S32 | next:3861 (`ci_watch`) | CI watch reported on another commit — #23 | "`auto-dev continue` watches it again" | R(lift), F (no S) | **Yes** (script re-watches with `--sha`) | bureaucracy | **remove**: re-issue `ci-watch --sha` automatically once |
| S33 | next:3894 | CI red from code and the CI correction changed nothing | "never merge over it" | R(reopen), F (no S) | Sometimes | safety | keep the no-ship rule; **relax** to one more correction by a fresh coder before stopping |
| S34 | next:3904 | triager SECRET — #15 | "fix the secret, re-run CI" | R(lift), F (no S) | No | safety | keep |
| S35 | next:3912 | triager INFRA / FLAKY / UNKNOWN — #15 | "not something the code can fix" | R(lift), F (no S) | FLAKY/INFRA: **yes** (`gh run rerun --failed`) | bureaucracy | **relax**: one automatic rerun of the failed jobs for FLAKY/INFRA, then stop |
| S36 | next:3945 (`whole_gate_step`) | CI unwatchable and the whole gate is red — #9 | "never ship a red build" | R(gate), S, F | **Yes** — unlike S14 the coder never even gets one correction | bureaucracy | **relax**: give it the same coder correction `gate_step` gives (next:2180) |
| S37 | next:4019 | merge outcome unknown | "never merge again; check gh pr view" | — | No | safety | keep |
| S38 | next:4041 | GitHub didn't merge (queued/refused) — #18 | "what merge-pr printed" | R(clear), F (no S) | No | contract | keep |
| S39 | next:4047 | CI red at the main gate — #17 | "never merge over it" | R(lift), F (no S) | No | safety | keep |
| S40 | next:4211 (`rewritten_push`) | worktree branch rewritten, PR still at run's push — #16 | "push it yourself with --force-with-lease" | R, F (no S) | No (force push) | safety | keep |
| S41 | next:4275 (`outside_push`) | someone pushed to the PR branch — #16 | "bring them in with `git merge --ff-only …` (+stash), then continue" | R, F (no S) | **Yes** — the command is printed; the pipeline re-checks everything after | bureaucracy | **replace**: `next` does the ff-only merge (stash/pop when needed) itself and re-checks; stop only on a real conflict (and then hand the conflict to the coder) |

Also not a stop but the same friction: **CI CONFLICT with the base** (cmd_ship.py:56-69, ship.md:26-31): the user must merge the base in by hand; the main gate shows CI "not run". The maintainer has asked for base conflicts to be resolved without asking. **Replace**: merge base in the worktree, coder resolves conflicts, full re-check (gate, pass), push. (bureaucracy)

### 1b. Setup (`cmd_setup.py`) and resume

| # | file:line | Condition | Opts | Cat | Suggestion |
|---|---|---|---|---|---|
| S42 | setup:509 | `--base` differs from the existing run's base | — | contract | keep |
| S43 | setup:522 | user chose Stop at profile / gate-check question | — | contract | keep |
| S44 | setup:531 | preflight (gh, origin, python, PyYAML) — #1 | — | mechanical | keep |
| S45 | setup:560 | invalid `.auto-dev.yml` — #2 | — | contract | keep |
| S46 | setup:595 | validate-config couldn't check the saved profile | — | mechanical | keep |
| S47 | setup:645 | setup worker spawned 3 times, no result | — | mechanical | keep (same fix as S6) |
| S48 | setup:864 | profiler left no usable draft twice — #2 | — | bureaucracy | relax: re-brief with the validation errors a third time (draft errors are form) |
| S49 | setup:1025 | init stopped before the run existed | — | mechanical | keep |
| S50 | setup:1030 | setup failed, run kept — #3 | — | mechanical | keep |
| S51 | `resume` OLD-VERSION — #4 | run from 3.x/4.x/5.x | — | mechanical | keep (schema) |

### 1c. Stops/asks that are gates or pauses (exit 5, not counted above)

| Gate | Where | When | Cat | Suggestion |
|---|---|---|---|---|
| Profile question | setup | no saved profile | contract | keep (first run per repo only) |
| Gate-check question | setup | saved check's tool not adopted | contract | keep |
| Jira | next:1586 | ticket + FITS | bureaucracy | relax: `.auto-dev.yml jira.auto_move: true` moves without asking (best effort already) |
| Post-plan | next:1846 (`post_plan_gate`) | high risk, or blockers left after the one revision, or config | contract | relax: high risk alone doesn't force it; keep for open blockers |
| Open PR | next (off by default, `gates.open_pr`) | config | contract | keep |
| Ready for review | next:~3560 | always | contract | keep — it is where the D-items from S10/S16/S18/S19/S24 should land |
| Pre-existing security triage | cmd_review.py:145 | per finding at ready gate | bureaucracy | relax: default `separate`, ask only when the user opts in |
| Main gate | next:4029 | always | contract/safety | **keep** (nothing merged without the user) |
| Cleanup worktree | next:4097 | after the final report | bureaucracy | relax: `.auto-dev.yml cleanup: remove|keep`, ask only when unset |
| Risk re-check (silent escalation) | next:1911-1936 | sensitive path, a sensitive *word* in added lines (`token`, `session`, `migration`, …), >25 files or >800 lines | bureaucracy | relax: drop the added-words trigger (it escalates on any mention of "token"/"session"), keep paths and size; escalation triples review spawns and mutation cap 3→20 |

---

## 2. Refusals of a worker's result (54)

Flow for every refusal: `record_job` (work:1867) raises `Refused` → issues saved in
`state["refused"]` → the same `next` re-briefs the job (`pending_briefs`,
next:1442) with `previous_issues` = `REFUSED_RETRY` + issues (work:831) → after
3 sends (`MAX_EMITS`, next:311) → stop S7. A capped worker with no result file gets
one re-spawn (`NO_RESULT_RETRY`, work:842) → stop S6.

### 2a. `record` (cmd_work.py)

| # | file:line | Refused when | Cat | Suggestion |
|---|---|---|---|---|
| R1 | work:1147 | MISSING: no `returns/<w>-<n>.json` | mechanical | keep; first try `SendMessage` to the same agent ("write your result") before a fresh spawn |
| R2 | work:1150 | MALFORMED: not JSON | bureaucracy | relax: parse the `auto-dev-result` block from the agent's reply too; accept fenced JSON/YAML |
| R3 | work:1171-1193 | wrong `worker`, bad `status`, `next` not allowed in mode, any result-block key missing | bureaucracy | relax: worker comes from the job; missing keys default `none`/`0`; only an unknown `next` refuses |
| R4 | work:1196-1204 | a count isn't a plain int | bureaucracy | relax: take the leading integer (as `_int` in next:4313 does) |
| R5 | work:1920 → tree_guard.py:217 (GUARDED = planner, plan-critic, review-judge, triager, tree_guard.py:31) | a read-only worker changed a repo file: reverted, backed up, refused | safety | keep the revert; **don't refuse** — revert, note it, accept the result |
| R6 | work:1223-1228 | a spec judge's return, PLAN.md changed since its brief | contract | relax: script restores PLAN.md from the brief's copy and accepts (the worker can't be trusted to "put it back") |
| R7 | work:1229-1234 | fixer status ≠ ok with `next: FIXED` | bureaucracy | relax: coerce to blocked/none |
| R8 | work:1238 (`edited_check_issues` 1253) | coder changed/removed a committed acceptance-check line | evidence | **keep** (core guarantee) |
| R9 | work:1240 (`tester_untouched_issues` 400) | tester not ok / STANDS / UNREACHABLE but tree changed | evidence | relax: auto-revert like R5 |
| R10 | work:1393 → `check_plan` 2281, `check_conditions` 2299 | PLAN.md headings not in order, missing Example/Edge/Verify-by line, Risk / Review effort values, duplicate ids | bureaucracy | relax: headings any order; missing Edge → `none`; refuse only a condition with no Verify-by |
| R11 | work:1451 | planner `risk` ≠ PLAN.md `Risk:` | bureaucracy | **remove** the key: read the tier from PLAN.md |
| R12 | work:1454-1456 | planner `next` (FITS/OVERSIZED) ≠ Size check | bureaucracy | **remove**: derive from PLAN.md |
| R13 | work:1457 | a revision keeps OVERSIZED | contract | keep |
| R14 | work:1460 | security criteria but `Risk:` not high | safety | **replace**: auto-raise to high (risk never goes down anyway) |
| R15 | work:1398-1402 (`PLANNER_VALUES`) | enumerated planner keys out of range | bureaucracy | relax: default unknown → `none` |
| R16 | work:1465-1488 | critic `next`/`blockers`/`risk` ≠ its review file | bureaucracy | **remove** the keys: derive from the review file |
| R17 | work:1486 | critic review says standard on a high-risk run | safety | replace: ignore the lower tier silently (it never lowers) |
| R18 | artifacts.py:668 (via `written_files`/`check_file`) | plan review has >7 blockers or a blocker lacks Evidence/Change | context | relax: keep the first 7, drop the rest into an appendix; no refusal |
| R19 | work:1409 (`art.manifest`) + check_file MANIFEST Kind | MANIFEST.md unparsable, Kind not fail-to-pass/pass-to-pass | bureaucracy | relax: tolerant parse |
| R20 | work:1410-1414 | `ambiguous` set but no AMBIGUOUS.md | bureaucracy | relax: if missing, read the readings from the reply |
| R21 | work:266 (`tester_issues`) | a file MANIFEST.md names isn't in the worktree | evidence | keep |
| R22 | work:275-318 (`tester_tree_issues`) | tester changed committed check lines / other files MANIFEST names | evidence | keep |
| R23 | work:418-460 (`fault_issues`) | fault mode: no check whose Base run "failed on the built code", WRITTEN/UNREACHABLE mismatch | evidence | keep |
| R24 | work:1421-1426 | coder `BLOCKED` ≠ `blocked` count, or no blocked file | bureaucracy | **remove** the count: BLOCKED iff the file has lines |
| R25 | work:1336-1348 | coder `deviations` ≠ lines in deviations file | bureaucracy | **remove** the count: count the file |
| R26 | work:1309-1325 | `spec_problems` count ≠ file; worker/mode may not report; unknown condition id | bureaucracy | remove the count; keep the id check as a warning |
| R27 | work:1688-1697 | verifier `next` ≠ `eval-status` | bureaucracy | **remove**: eval-status decides `next` |
| R28 | work:1698-1700 | CORRECT with empty corrections.md | evidence | keep |
| R29 | work:1674 (`held_back_report_issues`) | held-back rows not backed by a run (experiment, off by default) | evidence | keep |
| R30 | work:2045 (SPEC_EVAL branch), `level_problems` 2130, `fault_problems` 2235 | verdict values, `Tree:` line, Level wording, Level above lowest check, `running system` without an app transcript | evidence (Level wording = form) | keep the proof checks; relax the wording rules (accept the level keyword anywhere in the cell) |
| R31 | work:1705-1733 | judge: no JUDGMENT.md; must_fix_open/revote/next ≠ CODE_REVIEW.md | bureaucracy | remove counts: derive from CODE_REVIEW.md |
| R32 | work:1736-1764 | reviewer counts ≠ CODE_REVIEW/SECURITY_REVIEW | bureaucracy | remove counts |
| R33 | work:1767-1785 | security reviewer counts ≠ SECURITY_REVIEW | bureaucracy | remove counts |
| R34 | work:1806-1829 | triager file paths / `next` / counts ≠ triage files | bureaucracy | remove: the script names the paths and counts |
| R35 | work:1638-1663 | lookup: ANSWERED with empty file; OUT_OF_SCOPE with anything but one decline line; decline citing `file:line` | context | relax: drop the "more than one line" and `file:line` refusals; keep empty-answer |
| R36 | work:1525-1543 | fixer report missing, or no Proposal / Why-not / Changed section | bureaucracy | relax: accept the reply text as the report |
| R37 | work:1533-1539 | fixer moved HEAD | safety | keep (but script could `reset --soft` itself) |
| R38 | work:1544-1561 | fixer's Changed section doesn't name every changed path | bureaucracy | **remove**: the script already computes the list (tree_guard) — write it into the report |
| R39 | work:1576-1611 (`amended_issues`) | dropped test still in its file; condition left with no check and no Not-automatable row | evidence | keep |
| R40 | work:1666 (`coder_bound`), `check_corrections` 2316 | required-changes file: first line not `# Required changes`, no numbered entry; names a held-back check | bureaucracy (leak = evidence) | relax the template; keep the leak check |
| R41 | work:2045-2104 (CODE_REVIEW / SECURITY_REVIEW / R<k> / VOTES) | missing header lines or sections | bureaucracy | relax: script scaffolds missing empty sections |
| R42 | next:1806 (`manifest_gaps` → `check-manifest`) | condition with no check → tester re-spawned once (no round), then S11 | evidence | keep (see S11) |

### 2b. Other scripts

| # | file:line | Refused when | Cat | Suggestion |
|---|---|---|---|---|
| R43 | cmd_ship.py:10-12, 29-31 (`commit`) | reports stale vs the tree | evidence | keep (it re-runs, not a stop) |
| R44 | cmd_ship.py:13-14 | a committed acceptance-check line changed | evidence | keep |
| R45 | cmd_ship.py:15-18; check-staged.py | `.auto-dev/` staged, staged set ≠ changed set, unstaged leftovers | safety | keep (moot once scratch leaves the worktree) |
| R46 | cmd_ship.py:24-28 | a file the app left is in the worktree | bureaucracy | see S26 |
| R47 | cmd_pr.py:22-25, 75-77 | WRITE line left, pr-write mark line lost, heading changed, section unwritten, title placeholder | bureaucracy | relax: unfilled WRITE → fill `N/A` and publish; keep title |
| R48 | cmd_pr.py:25-35, cmd_ship.py:855-862 (`lint_body`) | body >60k after cutting, evidence block missing, running-app evidence invalid | evidence | keep |
| R49 | cmd_run.py:17-60, 410-540 | `run` runs only profile commands; paths must be in the worktree; output only under the artifact dir; quoted placeholders | safety | keep (but see hook proposal, §5) |
| R50 | cmd_state.py:26-31, 56-59 | `budget raise` only right after a budget stop / ready gate, n 1-10 | bureaucracy | relax: allow any time the user asks |
| R51 | overrides.py / tables.md "override is refused" | override when no stop, sign-off not offered, fix with no text | contract | keep |
| R52 | work:953-1040 (`brief`) | missing slot, unknown worker/mode | mechanical | keep |
| R53 | cmd_state.py (`gate`), tables.md gate-check | choice not offered; `drop` leaving no test check | contract | keep |
| R54 | `amend-checks` (tables.md, _Overriding_) | only while a fix is open | contract | keep |

Note on the hidden refusal behind S14: `agents/coder.md:125-129` — "Never edit a
file under {{artifact_dir}}/, add it to an ignore file or change a command to
hide it: when a check fails only on those files, it still fails… the run's own
gate stops there and the user decides." And `exclude-artifacts.py` only writes
`.auto-dev/.gitignore` = `*` (never `.git/info/exclude`), which `git` honours but
tools like `prettier --check .`, `eslint .` or `markdownlint **` don't. The
pipeline guarantees this stop for any repo whose gate scans the tree with a
tool that doesn't read nested `.gitignore` files.

---

## 3. Caps and budgets

| Cap | Value | Where | When hit | Cat | Suggestion |
|---|---|---|---|---|---|
| Iteration budget | 4 rounds (`iteration_budget`) | cmd_init.py:116; spent `next`:487 `spend` | S1 stop (#11), or open findings to ready gate | contract | relax: default 6; ask with +n options |
| `budget raise` | 1-10, only at a budget stop/ready gate | cmd_state.py:26 | refused | bureaucracy | relax (R50) |
| `MAX_EMITS` | 3 sends of one brief | next:311 | S7 | bureaucracy | keep after §2 cuts |
| Turn caps `maxTurns` | coder 150, acceptance tester 120; others none | agents/coder.md:6, agents/acceptance-tester.md | one keep-edits re-spawn, then S6 | mechanical | relax: resume the same agent first; consider dropping caps on Opus |
| `run gate` attempts | 3 failing runs per check per spawn | cmd_run.py:242, 926; coder.md:119-122 | coder must stop fixing that check, report it | bureaucracy | relax to 5, or count only runs after an edit |
| Gate red → coder correction | 1 (free) | next:2172-2185 | S14 | bureaucracy | 2, with scope rules relaxed |
| Whole-gate red (CI unwatched) | 0 corrections | next:3945 | S36 | bureaucracy | 1, as above |
| `GATE_ASKS` | 3 asks per tree | next:2187 | S15 | mechanical | replace with detached gate + wait |
| Plan revision for critic | 1 (a round), critic re-check 1 | next:1640-1670 | blockers → post-plan gate | contract | keep |
| Plan review blockers | ≤7 | artifacts.py:668 | refusal R18 | context | relax |
| Tester gaps | 1 more go | next:1724 | S11 | evidence | relax (Not automatable) |
| Ambiguous condition | planner decides once | next:1700 | S10 | bureaucracy | planner's reading binds |
| Coder BLOCKED | planner decides once per change | next:2240 | S16 | bureaucracy | 2, planner binds |
| Blocked/failed worker | respawn once (`BLOCKED_ONCE` note, work:805), twice → stop | next:1458 `not_ok`; next:2985 `failed_twice` | S8 / S22 | bureaucracy | route reason before asking |
| Re-vote | 2 tries per slot | next:3238 | S23 | bureaucracy | abstain |
| Correction for a review/CI finding set | 1 (`closed_correction` → never again) | next:3290, 3893 | S24 / S33 | bureaucracy | ready gate / one fresh retry |
| Stale re-check | 1 (`stale_twice`) | next:3582 | S12 | mechanical | keep |
| pr publish "unwritten" | 1 go back to write | next:3727 | S30 | bureaucracy | 1 go for any form problem |
| `IN_FLIGHT_HOURS` | 3 h before an unrecorded brief is re-sent unasked | next:314 | re-send | mechanical | keep |
| `CHECKPOINT_EVENTS` | 80 state events (~35 workers) / `checkpoint_events` | next:315, 1536 | exit 6: session ends, user says `auto-dev continue` in a fresh session | context | relax: raise to ~150 for 1M-context sessions, or base it on measured orchestrator tokens rather than events |
| Mutation cap | 20 high risk / 3 standard | state.py:69 | verifier keeps that many mutants | evidence/context | keep |
| Risk re-check | >25 files or >800 lines, sensitive paths or words | next:1906-1936 | run turns high-risk (panel ×3 + judge + security + 20 mutants + post-plan… ) | bureaucracy (words) | drop word trigger |
| CI timeout | 30 min (`ci_timeout_minutes`), watch 540 s, grace 300 s | cmd_init.py:116; cmd_ship.py:47-55 | TIMEOUT → gates show "not monitored"; whole gate re-run | mechanical | keep |
| `run` timeout | 2× measured whole run, ≥600 s | cmd_run.py docstring | check fails | mechanical | keep |
| One command < 3 min; `run wait` 170 s | agent files; cmd_run.py | Bash backgrounds at 180 s | mechanical | keep (tool limit) |
| PR body | 60,000 chars | cmd_ship.py:855 | output cut, then refusal | mechanical | keep |

---

## 4. The orchestrator's own restrictions

| # | Rule | Where | Cat | Suggestion |
|---|---|---|---|---|
| O1 | Never read source, diffs, CI logs or PR comments; ask `lookup` | SKILL.md hard rule 1; tables.md _Lookups_ | context | keep for diffs/source; **relax** for ≤40-line artifacts the run wrote (lint report tails, a stop's named file) — a lookup spawn to read 20 lines costs more than the read |
| O2 | Never judge the build or edit an artifact; pass files on unedited | rule 2 | evidence | keep |
| O3 | Spawn exactly the agent `next` names with its PROMPT; no `model`, `effort` only when printed | rule 3 | mechanical | keep |
| O4 | Only `autodev.py` writes state.json / WORK_LOG.md | rule 4 | evidence | keep |
| O5 | Never commit `.auto-dev/`, `--force`, `--admin`; don't work around a refusal | rule 5 | safety | keep |
| O6 | Never weaken security to finish | rule 6 | safety | keep |
| O7 | Never skip a step or run one `next` didn't print | SKILL.md _The loop_ | contract | keep (it is the design) |
| O8 | Never write a retry brief (`brief --retry`), never fix a worker's file | SKILL.md _After a worker returns_ | bureaucracy | keep the rule, but make the script repair form (§2) so retries are rare |
| O9 | Never edit `.auto-dev/` or fix the cause yourself to get past a stop; the override is the way | SKILL.md _A stop_ | contract | relax: let the orchestrator propose a fix instruction to the user ("type 'ok' to have the fixer do X") — the user still consents |
| O10 | `budget raise` only with a number the user typed; never add rounds unasked | SKILL.md; tables.md | contract | keep, but ask with options (S1) |
| O11 | Never read lint reports or the code at the quality gate | build.md §2 | context | relax with O1 |
| O12 | On CONFLICT: tell the user to merge the base; "You never merge or edit the code" | ship.md:26-31 | bureaucracy | replace (§1a note): script merges base, coder resolves |
| O13 | Push exactly as printed; on rejection tell the user and stop | ship.md:84-88 | safety | keep |
| O14 | Never post on the PR; never read code to tick a checklist item | ship.md:135-171 | context | keep |
| O15 | Never revert, re-push or fix main-CI failure after merge | ship.md:206 | safety | keep |
| O16 | Jira: only move, never comment; ask first | gates-and-jira.md:3, 26 | contract | relax ask (config) |
| O17 | Never edit the user's settings files (permissions) | profiles.md:447 | safety | keep |
| O18 | Never edit a profile yourself | plan.md step 2 | contract | keep |
| O19 | Don't re-read a reference file in a session; read only what the runbook names | SKILL.md _Reading discipline_ | context | keep |
| O20 | Never ask the user to switch model | SKILL.md intro | — | keep |
| O21 | Lookups: fact, never a verdict (OUT_OF_SCOPE) | tables.md _Lookups_; R35 | context/evidence | keep |
| O22 | Never edit `evidence/running/` by hand | ship.md:50; tables.md | evidence | keep |
| W1 | Workers: "Never ask the user anything" | every agents/*.md line ~11 | contract | keep |
| W2 | Coder: never touch `.auto-dev/`, ignore files or commands to hide a failure; never modify acceptance checks; never commit | agents/coder.md:14, 125-129, 137-151 | evidence (checks) / bureaucracy (ignore files) | keep the acceptance-check rule; **relax** ignore/config: allowed as a recorded deviation the reviewer sees |
| W3 | Planner / critic / judge / triager / verifier / reviewer: never modify source; planner and critic have no Bash | agent frontmatter `tools:` | evidence (role separation) | keep; planner without Bash is context/accuracy friction (can't run `git log`, a quick script) — consider read-only Bash |
| W4 | Fixer: the user's instruction and nothing more; NEEDS_CONSENT otherwise | agents/fixer.md:3, 83, 127 | contract | relax: allow "and what the instruction obviously needs" (imports, a test update), listed in Changed |

---

## 5. Hooks and permission-driven rules

| # | Rule | Where | Cat | Suggestion |
|---|---|---|---|---|
| H1 | `SubagentStop` hook records each worker's tokens (`spawn-tokens.py`), always exit 0 | hooks/hooks.json | context (metrics) | keep |
| H2 | No `cd <path> && git …`; use `git -C` | every agent file; check-repo.py | mechanical | replace via H7 |
| H3 | No `$(…)`, no shell variables (not even TMPDIR), literal absolute paths | agents/*.md; work:989 comment | mechanical | replace via H7 |
| H4 | Workers never type a profile command: `autodev.py run gate|test` wrapper | cmd_run.py:17-22; coder.md:95-96 | mechanical (+ safety: runs only confirmed commands) | keep the wrapper (it also records attempts/output); drop the prose policing |
| H5 | `run wait` for calls Bash moved to background (180 s); never poll | coder.md:15-26 | mechanical | keep (tool limit) |
| H6 | `BLOCKED_ONCE`: on a refused call, rewrite it in full and go on; on a person's denial, return blocked | work:805-810 | mechanical | keep |
| H7 | — (missing) | — | — | **add** a plugin `PreToolUse` hook that returns `allow` for Bash calls that are `python3 <skill-dir>/scripts/…` or a confirmed profile command run in the run's worktree (and `git -C <worktree>` read commands). Removes most prompt-driven blocked/failed results (S8, S22) and much of H2/H3 prose. Scope it narrowly; it is the one item here with real security weight |
| H8 | Quality gate run by the orchestrator as a script, 600000 ms timeout; background when longer | build.md §2; next:2205 | mechanical | replace with detached gate + wait (S15) |
| H9 | Ticket text to a file under `$TMPDIR` | plan.md step 1 | mechanical | keep |
| H10 | Permissions guidance shown at the profile question (allow rules, sandbox allowWrite) | profiles.md:436-560 | mechanical | keep; ship H7 and shorten it |
| H11 | "Auto mode can refuse an agent's own edit of those files as test removal" | tables.md _Overriding_ | mechanical | note only |
| H12 | `~/.claude/` writes always prompt | profiles.md:433 | mechanical | keep (profiles live in ~/.config) |

---

## 6. Top 10 changes, ranked by friction removed per unit of risk added

1. **Move the run's scratch out of the worktree** (`.auto-dev/` → `<git-common-dir>/auto-dev/<run>/`, or a sibling folder). Repo-wide tools (`prettier --check .`, `eslint .`) can't see it any more. That kills the S14 example class and makes R45/check-staged's artifact checks and the coder's `.auto-dev` rule moot. Risk ≈ 0, though the change is large (paths everywhere).
2. **Derive, don't cross-check.** `record` reads counts and `next` tokens from the artifacts (R11, R12, R16, R24-R27, R31-R34, R38) and refuses only a missing or invalid artifact. Most MISMATCH refusals and most S7 stops go away. Risk ≈ 0, because the artifact is already the source of truth.
3. **Lenient return parsing.** Missing keys default to `none`/`0`, the worker name comes from the job, take the leading integer of a count, and read the result block from the reply when no file was written (R2-R4, R7, R15, R36). Risk ≈ 0.
4. **Make the red gate fixable.** Baseline the gate on the base commit, so failures that are identical there are pre-existing and non-blocking (named in the PR). Allow 2 coder corrections. Let the coder edit tool ignore/config as a recorded deviation. Give S36 (whole gate, CI unwatched) the same correction. "Nothing ships red" still holds for failures the change introduces. Low risk.
5. **Let the script do safe git/CI chores itself.** An outside push becomes an ff-only merge (with stash/pop when needed) and a re-check (S41). A base CONFLICT becomes a merge with the coder resolving, then a full re-check. A CI watch on the wrong commit is re-watched (S32). FLAKY/INFRA get one rerun of the failed jobs (S35). There is still no force-push, and everything is re-checked before ship. Low risk.
6. **Move contract disputes from mid-run stops to ready-gate decisions.** S10 (the planner's reading binds), S16 (the planner's second decision binds), S18 (spec problems), S19 (STANDS stands) and S24 (non-security open findings) become D-items on the ready-for-review gate. The user still owns the contract before anything is marked ready or merged, and independent tests are untouched. Low-medium risk (some wasted work if the user disagrees).
7. **Self-heal worker failures.** A missing result or a turn cap gets a `SendMessage` to the same agent ("write your result now") before a re-spawn (S6, R1). A second `blocked` goes to the planner with the worker's reason before the user (S8, S22). A panel that produces nothing falls back to the solo reviewer (S20). A missing re-vote counts as an abstention (S23). Low risk.
8. **Auto-recover state the script can prove.** MUTATION_LEFT_CHANGES restores from the snapshot and re-runs the verifier (S21). Files the app left get backed up and excluded locally (S26/R46). A guarded worker's repo edit, or PLAN.md changed by a judge, is reverted and accepted, not refused (R5, R6, R9). The first evidence retry is automatic (S31). Low risk, because each is checked after the restore.
9. **Budget and pauses as options, not dead ends.** Default budget 6. The budget stop asks "+1/+2/+3/stop" (S1, R50). OVERSIZED becomes a gate with "build slice 1" (S4). Config defaults stand in for the Jira, cleanup and pre-existing-security questions. The sensitive-*word* trigger in the risk re-check goes. Low risk: the user still decides, just faster.
10. **A permission hook instead of command-writing rules.** A plugin `PreToolUse` hook allows `autodev.py` and the confirmed profile commands in the run's worktree. The prompt-driven blocked results go, and so does most of the `git -C` / no-`$()` / no-variable policing (H2, H3, H7). This one carries the most real risk (it auto-approves commands), so scope it to exact command prefixes and the worktree path.

---

## 7. Counts by category

**Stops (51):** mechanical 18 · bureaucracy 14 · contract 11 · safety 6 · evidence 2 · context 0.
(Gates/pauses in §1c are not counted. Of the 7 listed, 4 are bureaucracy: Jira, pre-existing security triage, cleanup, and the risk-word escalation.)

**Refusals (54):** bureaucracy 26 · evidence 13 · safety 6 · contract 5 · mechanical 2 · context 2.

Nearly half the refusals are form cross-checks: a count or token that the script could derive from the file the worker already wrote. About a quarter of the stops are bureaucracy, and they cluster in two places. In the Build stage, "a free step came round a second time" leads straight to a stop. In the Ship stage, the script prints a safe command and makes the user run it.
