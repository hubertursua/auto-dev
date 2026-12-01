#!/usr/bin/env python3
"""auto-dev's one entry point: autodev.py <subcommand> [options].

Every mechanical step of the pipeline is a subcommand, so a user allows one
command (`python3 <skill-dir>/scripts/autodev.py *`) instead of many. Only these
subcommands write `.auto-dev/state.json`; `WORK_LOG.md` is generated from it.

Usage:
    python3 <skill-dir>/scripts/autodev.py <subcommand> --help

Subcommands:
    init      create the run: preflight, config, worktree, seeded files, setup,
              state (`next --repo` runs it)
    resume    find the run to continue: FRESH, RESUME, ASK, FINISHED, OLD-VERSION
    show      print the run's state
    phase     set a phase's status
    note      record a decision or assumption
    budget    show the iteration budget, spend one round before a correction, or
              add rounds after the budget ran out
    gate      record a gate decision
    mark      record a step done outside autodev.py (a Jira move, the push)
    handoff   write HANDOFF.md and print the restart message (a checkpoint, or the user stops)
    commit    stage by name, check, commit, and verify the commit (Phase 6)
    ci-watch  poll the PR's checks, bounded; green, red, pending, unavailable or conflict
    merge-pr  merge the PR locked to the checked commit, never --admin
    pr        publish: open the one PR, or refresh its description in place
    cleanup-worktree   remove the worktree after the final report
    check-manifest     check the acceptance tester's MANIFEST.md against PLAN.md
    eval-status        turn SPEC_EVAL.md into ALL_MET, CORRECT, REPAIR or STOP
    commit-tests       commit the acceptance checks as their own commit (Phase 3, repairs)
    amend-checks       drop or add acceptance check rows for a fix the user asked for
    security-reviewer  name the security reviewer to spawn for this PLAN.md
    votes              plan the code-review re-votes, or apply them
    review-build       build CODE_REVIEW.md from the review judge's JUDGMENT.md
    brief              write a worker's brief file and print the prompt to spawn it with
    record             check a worker's result against its artifacts; update state
    check-artifact     check an artifact against its template before returning it
    mutants   pick which mutants a verifier re-check runs again; record a finished pass
    run       run one of the profile's gate or test commands in the worktree, or
              wait for one
    quality-gate       run the quality gate (a lone test check scoped to the change
                       when CI is watched) and write its lint reports
    verify    the verifier's routine steps: prep a pass, then compare the tree
    app       start the repo's app as the profile's run recipe says, run one of
              its exercise commands against it, and always stop it
    next      print the pipeline's one next action (the orchestrator's loop); with
              --repo, before the run exists, Phase 1's setup
    setup-answer       record the user's answer to the profile or gate-check question
                       (Phase 1)
    override  answer a stop: fix it as the user says, retry, sign off, talk, leave

Every subcommand takes --json. Exit codes, the same for all:
    0  success
    1  failed, or stop and report: the reason is printed
    2  could not run (bad arguments, missing state, an unexpected error) — never
       a pass
    3+ as the subcommand's --help says
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import (
    cmd_amend,
    cmd_app,
    cmd_checks,
    cmd_gate,
    cmd_handoff,
    cmd_init,
    cmd_mutants,
    cmd_next,
    cmd_pr,
    cmd_resume,
    cmd_review,
    cmd_run,
    cmd_setup,
    cmd_ship,
    cmd_state,
    cmd_tests,
    cmd_verify,
    cmd_work,
    overrides,
)
from lib.output import CANNOT_RUN, Fail, report_failure
from lib.proc import CommandError
from lib.state import StateError

COMMANDS = {
    "init": (cmd_init, cmd_init.main),
    "resume": (cmd_resume, cmd_resume.main),
    "show": (cmd_state, cmd_state.show),
    "phase": (cmd_state, cmd_state.phase),
    "note": (cmd_state, cmd_state.note),
    "budget": (cmd_state, cmd_state.budget),
    "gate": (cmd_state, cmd_state.gate),
    "mark": (cmd_state, cmd_state.mark),
    "handoff": (cmd_handoff, cmd_handoff.main),
    "commit": (cmd_ship, cmd_ship.commit),
    "ci-watch": (cmd_ship, cmd_ship.ci_watch),
    "merge-pr": (cmd_ship, cmd_ship.merge_pr),
    "cleanup-worktree": (cmd_ship, cmd_ship.cleanup_worktree),
    "check-manifest": (cmd_checks, cmd_checks.check_manifest),
    "eval-status": (cmd_checks, cmd_checks.eval_status),
    "commit-tests": (cmd_tests, cmd_tests.main),
    "amend-checks": (cmd_amend, cmd_amend.main),
    "security-reviewer": (cmd_checks, cmd_checks.security_reviewer),
    "votes": (cmd_review, cmd_review.votes),
    "review-build": (cmd_review, cmd_review.review_build),
    "brief": (cmd_work, cmd_work.brief),
    "record": (cmd_work, cmd_work.record),
    "check-artifact": (cmd_work, cmd_work.check_artifact),
    "mutants": (cmd_mutants, cmd_mutants.main),
    "run": (cmd_run, cmd_run.main),
    "quality-gate": (cmd_gate, cmd_gate.main),
    "verify": (cmd_verify, cmd_verify.main),
    "app": (cmd_app, cmd_app.main),
    "next": (cmd_next, cmd_next.main),
    "setup-answer": (cmd_setup, cmd_setup.answer),
    "pr": (cmd_pr, cmd_pr.main),
    "override": (overrides, overrides.main),
}
# Modules whose add_arguments() also takes the subcommand's name.
NAMED = (cmd_state, cmd_ship, cmd_checks, cmd_review, cmd_work, cmd_pr)


# One line per subcommand, from the "Subcommands:" list in this docstring.
# A line indented past the names continues the one above it.
SUMMARIES = {}
for _line in __doc__.split("Subcommands:")[1].split("\n\n")[0].strip("\n").splitlines():
    if _line.startswith("    ") and not _line.startswith("     "):
        _name, _, _text = _line.strip().partition(" ")
        SUMMARIES[_name] = _text.strip()
    elif SUMMARIES:
        SUMMARIES[_name] += " " + _line.strip()


class Parser(argparse.ArgumentParser):
    """argparse, but a usage error exits 2 with an `ERROR:` line."""

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"ERROR: {message}", file=sys.stderr)
        sys.exit(CANNOT_RUN)


def build_parser():
    parser = Parser(prog="autodev.py", description=__doc__,
                    formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", parser_class=Parser)
    for name, (module, _) in COMMANDS.items():
        doc = module.__doc__
        child = sub.add_parser(name, description=doc, help=SUMMARIES.get(name, ""),
                               formatter_class=argparse.RawDescriptionHelpFormatter)
        if module in NAMED:
            module.add_arguments(child, name)
        else:
            module.add_arguments(child)
        child.add_argument("--json", action="store_true", help="print JSON")
    # The detached setup runner init starts; not for direct use.
    runner = sub.add_parser("_run-setup")
    runner.add_argument("artifact_dir")
    # The detached mutation runner `mutants run` starts; not for direct use.
    mutants = sub.add_parser("_mutants-runner")
    mutants.add_argument("artifact_dir")
    # The detached holder `app up` starts; not for direct use.
    holder = sub.add_parser("_app-holder")
    holder.add_argument("artifact_dir")
    return parser


def main(argv=None):
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    # `run … -- <arg> …` and `app do … -- <arg> …`: what follows the first `--`
    # is the command's own arguments, never autodev.py's options.
    extra = []
    if argv[:1] in (["run"], ["app"]) and "--" in argv:
        cut = argv.index("--")
        argv, extra = argv[:cut], argv[cut + 1:]
    args = parser.parse_args(argv)
    args.extra = extra
    if args.command is None:
        parser.print_help()
        return CANNOT_RUN
    if args.command == "_run-setup":
        return cmd_init.run_setup(args.artifact_dir)
    if args.command == "_mutants-runner":
        from lib import mutation_run
        mutation_run.runner(args.artifact_dir)
        return 0
    if args.command == "_app-holder":
        from lib import app_run
        app_run.holder(args.artifact_dir)
        return 0
    _, handler = COMMANDS[args.command]
    try:
        return handler(args)
    except Fail as exc:
        return report_failure(exc, args.json)
    except StateError as exc:
        return report_failure(Fail(str(exc), CANNOT_RUN, "ERROR"), args.json)
    except CommandError as exc:
        return report_failure(Fail(str(exc), CANNOT_RUN, "ERROR"), args.json)
    except Exception as exc:  # a crash must not exit 1, which means red or refused
        message = f"{type(exc).__name__}: {exc}".encode("utf-8", "replace").decode()
        return report_failure(Fail(message, CANNOT_RUN, "ERROR"), args.json)


if __name__ == "__main__":
    sys.exit(main())
