"""Tests for autodev.py's artifact parsers (check-manifest, eval-status,
votes, and the gate summaries through tests/lib_cli.py).

Run: python3 -m unittest discover -s tests -v   (from the repo root)

Fixture artifacts are in tests/fixtures/parsers/ and follow the templates in
skills/auto-dev/templates/. Examples are in TypeScript, as CLAUDE.md asks.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_autodev import AUTODEV, SCRIPTS, RunCase

sys.path.insert(0, str(SCRIPTS))

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "parsers"

PLAN = (FIXTURES / "PLAN.md").read_text()

MANIFEST = (FIXTURES / "MANIFEST.md").read_text()

BASE_RUNS = {
    "P1.txt": "Commit: abc\nCommand: npx vitest run\nResult: shows the due date: failed: no field\n"
              "rejects an invalid date: failed: got 200\nOutput:\n x\n",
    "P2.txt": "Commit: abc\nCommand: npx vitest run\nResult: sorts earliest first: failed: "
              "unsorted\nOutput:\n x\n",
    "PS1.txt": "Commit: abc\nCommand: npx vitest run\nResult: owner only: failed: 200\n"
               "Output:\n x\n",
}

SPEC_EVAL = (FIXTURES / "SPEC_EVAL.md").read_text()

CODE_REVIEW = (FIXTURES / "CODE_REVIEW.md").read_text()

SECURITY_REVIEW = (FIXTURES / "SECURITY_REVIEW.md").read_text()


HELD_BACK_NAMES = {"1": "a todo due next year shows that date",
                   "2": "three todos list in date order",
                   "S1": "a stranger setting a due date is refused"}


def held_back_folder(ad, ids=("1", "2", "S1"), not_written=()):
    """A tester's held-back/ folder in artifact dir `ad`: one check per id."""
    folder = Path(ad) / "held-back"
    (folder / "checks").mkdir(parents=True, exist_ok=True)
    (folder / "base-run").mkdir(exist_ok=True)
    rows = []
    for cid in ids:
        name = HELD_BACK_NAMES[cid]
        (folder / "checks" / f"c{cid.lower()}.test.ts").write_text("test")
        (folder / "base-run" / f"P{cid}.txt").write_text(
            f"Commit: abc\nCommand: npx vitest run\nResult: {name}: failed: no field\n"
            "Output:\n x\n")
        rows.append(f"| {cid} | `.auto-dev/held-back/checks/c{cid.lower()}.test.ts` :: "
                    f'"{name}" | integration | failed: no field |')
    skipped = "\n".join(["| # | Why no held-back check was written |", "|---|---|"]
                        + [f"| {cid} | its only checks are pass-to-pass |"
                           for cid in not_written]) if not_written else "None."
    (folder / "HELD_BACK.md").write_text(
        "# Held-back checks — due dates\n\n"
        "| # | Check (path :: test name) | Level | Base run |\n|---|---|---|---|\n"
        + "\n".join(rows) + f"\n\n## Not written\n{skipped}\n")
    return folder


def held_back_section(rows):
    """SPEC_EVAL.md's Held-back checks section from (id, held, committed, probe)."""
    return ("## Held-back checks\n| # | Held-back check | Committed checks | Own probe |\n"
            "|---|---|---|---|\n"
            + "".join(f"| {' | '.join(r)} |\n" for r in rows) + "\n")


def autodev(*args, cwd=None, env=None):
    return subprocess.run([sys.executable, str(AUTODEV), *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, env=env, check=False)


class ArtifactCase(unittest.TestCase):
    """A worktree-like folder with .auto-dev/ holding the fixture artifacts."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(self.tmp)], check=False))
        self.dir = self.tmp / ".auto-dev"
        acc = self.dir / "acceptance"
        (acc / "base-run").mkdir(parents=True)
        (self.dir / "PLAN.md").write_text(PLAN)
        (acc / "MANIFEST.md").write_text(MANIFEST)
        for name, text in BASE_RUNS.items():
            (acc / "base-run" / name).write_text(text)
        for path in ("src/due.acceptance.test.ts", "src/sort.acceptance.test.ts"):
            check = self.tmp / path  # the tester leaves its checks in the worktree
            check.parent.mkdir(parents=True, exist_ok=True)
            check.write_text("test")

    def cmd(self, *args):
        return autodev(*args, "--dir", self.dir)

    def write(self, rel, text):
        path = self.dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def spec_eval(self, v1="met", v2="met", e2="ran the sort", judgment="Justified",
                  defective="None."):
        self.write("SPEC_EVAL.md", SPEC_EVAL.format(tree="0" * 40, v1=v1, v2=v2, e2=e2,
                                                    judgment=judgment, defective=defective))


class ConditionIdTest(unittest.TestCase):
    """Conditions are P<n>, criteria PS<n> (references/tables.md, Codes); a run
    started before 5.3 wrote `3`, `S1`, and `C3.txt`/`CS1.txt`, and resumes."""

    def setUp(self):
        from lib import artifacts
        self.art = artifacts

    def test_every_form_a_run_has_written_reads_as_its_code(self):
        for given, code in (("P3", "P3"), ("PS1", "PS1"), ("3", "P3"), ("C3", "P3"),
                            ("S1", "PS1"), ("CS1", "PS1"), ("p2", "P2"), ("`P2`", "P2"),
                            (" 12 ", "P12"), ("03", "P3")):
            self.assertEqual(self.art.condition_id(given), code, given)
        for other in ("missing", "P3 (Edge)", "", "M4", "B1"):
            self.assertEqual(self.art.condition_id(other), other.strip())
        self.assertTrue(self.art.is_security("PS2"))
        self.assertTrue(self.art.is_security("S2"))
        self.assertFalse(self.art.is_security("P2"))

    def test_plan_items_in_either_numbering_parse_to_codes(self):
        new = ("## Conditions\nP1. Shows the due date.\n   - Example: x\n"
               "P2. Sorts by it.\n\n## Security/Compliance criteria\nPS1. Owner only.\n")
        old = new.replace("P1.", "1.").replace("P2.", "2.").replace("PS1.", "S1.")
        with tempfile.TemporaryDirectory() as tmp:
            for text in (new, old):
                path = Path(tmp) / "PLAN.md"
                path.write_text(text, encoding="utf-8")
                ids = [c["id"] for c in self.art.spec_conditions(path)]
                self.assertEqual(ids, ["P1", "P2", "PS1"], text)

    def test_a_table_s_condition_column_reads_as_codes_and_keeps_its_note(self):
        body = ("| # | Condition | Verdict |\n|---|---|---|\n| 1 | shows the date | met |\n"
                "| S1 | owner only | met |\n| 2 (Edge) | its edge | manual |\n"
                "| P3 | 3 retries are allowed | met |\n")
        rows = self.art.tables(body)[0][1]
        self.assertEqual([r["#"] for r in rows], ["P1", "PS1", "P2 (Edge)", "P3"])
        self.assertEqual(rows[3]["Condition"], "3 retries are allowed")
        mutants = ("| Mutant | Location | Change | Condition | Judgment |\n|---|---|---|---|---|\n"
                   "| M4 | `a.ts:1` | x | 2 | Test gap |\n| M5 | `a.ts:2` | y | — | Killed |\n")
        self.assertEqual([r["Condition"] for r in self.art.tables(mutants)[0][1]], ["P2", "—"])

    def test_a_condition_s_file_is_its_code_or_an_earlier_run_s_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(self.art.condition_path(folder, "P3", ".txt").name, "P3.txt")
            (folder / "C3.txt").write_text("x", encoding="utf-8")
            (folder / "CS1.txt").write_text("x", encoding="utf-8")
            self.assertEqual(self.art.condition_path(folder, "P3", ".txt").name, "C3.txt")
            self.assertEqual(self.art.condition_path(folder, "PS1", ".txt").name, "CS1.txt")
            (folder / "P3.txt").write_text("x", encoding="utf-8")
            self.assertEqual(self.art.condition_path(folder, "3", ".txt").name, "P3.txt")
            self.assertEqual(self.art.condition_path(folder, "P4").name, "P4")

    def test_a_folder_s_condition_files_are_found_under_either_name(self):
        # evidence/ holds other files beside the conditions' own.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("P1.txt", "PS1.txt", "C2.txt", "CS2.txt", "integrity.txt",
                         "probe-plan.txt", "changes.diff", "P3.md", "Pnotes.txt"):
                (folder / name).write_text("x", encoding="utf-8")
            self.assertEqual([p.name for p in self.art.condition_files(folder)],
                             ["C2.txt", "CS2.txt", "P1.txt", "PS1.txt"])

    def test_a_run_s_pre_5_3_files_are_renamed_once_to_their_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            ad = Path(tmp)
            for rel in ("acceptance/base-run/C2.txt", "acceptance/base-run/CS1.txt",
                        "held-back/base-run/C1.txt", "evidence/C2.txt",
                        "evidence/old-code/C3.txt", "evidence/integrity.txt",
                        "evidence/running/C2/shot.png"):
                (ad / rel).parent.mkdir(parents=True, exist_ok=True)
                (ad / rel).write_text(rel, encoding="utf-8")
            (ad / "evidence" / "P3.txt").write_text("taken", encoding="utf-8")
            (ad / "evidence" / "C3.txt").write_text("old", encoding="utf-8")
            renamed = self.art.rename_legacy_files(ad)
            self.assertEqual(len(renamed), 5, renamed)
            for rel in ("acceptance/base-run/P2.txt", "acceptance/base-run/PS1.txt",
                        "held-back/base-run/P1.txt", "evidence/P2.txt",
                        "evidence/old-code/P3.txt"):
                self.assertTrue((ad / rel).is_file(), rel)
            self.assertEqual((ad / "acceptance/base-run/P2.txt").read_text(),
                             "acceptance/base-run/C2.txt")  # the run itself, kept
            # A taken name, other files and the running-app folders stay.
            self.assertEqual((ad / "evidence" / "P3.txt").read_text(), "taken")
            self.assertTrue((ad / "evidence" / "C3.txt").is_file())
            self.assertTrue((ad / "evidence" / "integrity.txt").is_file())
            self.assertTrue((ad / "evidence/running/C2/shot.png").is_file())
            self.assertEqual(self.art.condition_path(ad / "evidence/running", "P2").name, "C2")
            self.assertEqual(self.art.rename_legacy_files(ad), [])  # once

    def test_what_state_json_holds_from_an_earlier_run_reads_as_codes(self):
        from lib import app_run, cmd_pr, held_back
        tree = "a" * 40
        with tempfile.TemporaryDirectory() as tmp:
            ad = Path(tmp)
            (ad / "SPEC_EVAL.md").write_text(f"# Acceptance evaluation\nTree: {tree}\n",
                                             encoding="utf-8")
            # A sign-off at the evidence stop, saved by 5.2 with the old numbers.
            state = {"overrides": [{"choice": "signoff", "stop": {
                "kind": "evidence", "signoff": {"tree": tree, "unverified": ["2", "S1"]}}}]}
            self.assertEqual(cmd_pr.unverified(state, ad), {"P2", "PS1"})
            # An `app do` the transcript recorded as condition 3 counts for P3.
            transcript = app_run.path(ad, "transcript")
            transcript.parent.mkdir(parents=True, exist_ok=True)
            transcript.write_text(json.dumps({"step": "exercise", "condition": "3"}) + "\n",
                                  encoding="utf-8")
            _, why = app_run.observations(ad, "P3", {})
            self.assertNotEqual(why, "`autodev.py app do` recorded no run for it")
            _, why = app_run.observations(ad, "P4", {})
            self.assertEqual(why, "`autodev.py app do` recorded no run for it")
        # The held-back conditions an earlier run saved are matched to the rows.
        state = {"settings": {held_back.SETTING: True},
                 "held_back": {"written": 1, "conditions": ["2"]}}
        text = (f"## {held_back.SECTION}\n| # | Held-back check | Committed checks | Own probe |"
                "\n|---|---|---|---|\n| 2 | passed | passed | passed |\n")
        ev = {"rows": [{"#": "P2", "Verdict": "met"}], "defective": ""}
        problems = held_back.spec_eval_problems(text, ev, Path(tmp), state)
        self.assertFalse([p for p in problems if "has no row" in p], problems)

    def test_a_fault_or_a_scope_names_a_condition_in_either_form(self):
        faults, problems = self.art.running_faults("- 2: still listed\n- PS1: open\n- C3: x\n")
        self.assertEqual(problems, [])
        self.assertEqual([cid for cid, _ in faults], ["P2", "PS1", "P3"])
        self.assertEqual(self.art.only_ids("ONLY conditions 1, S2, P3: why"),
                         ["P1", "PS2", "P3"])


class HeldBackManifestTest(ArtifactCase):
    """check-manifest and eval-status on a run that holds checks back."""

    def setUp(self):
        super().setUp()
        self.env = {**os.environ, "AUTO_DEV_HELD_BACK_DIR": str(self.tmp / "store")}
        self.switch(True)

    def switch(self, on):
        (self.dir / "state.json").write_text(json.dumps({
            "schema": 5, "worktree": str(self.tmp), "artifact_dir": str(self.dir),
            "repo": {"name": "app"}, "branch": "feat/due",
            "settings": {"held_back_checks": on}}))

    def check(self):
        return autodev("check-manifest", "--dir", self.dir, env=self.env)

    def test_off_the_folder_is_never_read(self):
        self.switch(False)
        r = self.check()  # no held-back/ folder, and none asked for
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        (self.dir / "held-back").mkdir()
        (self.dir / "held-back" / "HELD_BACK.md").write_text("not a manifest")
        self.assertEqual(self.check().returncode, 0)

    def test_on_each_condition_with_a_fail_to_pass_check_needs_one(self):
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        for cid in ("P1", "P2", "PS1"):
            self.assertIn(f"gap: {cid}: no held-back check and no Not written row",
                          r.stdout)
        held_back_folder(self.dir)
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        held_back_folder(self.dir, ids=("1", "S1"))
        r = self.check()
        self.assertIn("gap: P2: no held-back check and no Not written row", r.stdout)
        held_back_folder(self.dir, ids=("1", "S1"), not_written=("2",))
        self.assertEqual(self.check().returncode, 0)

    def test_a_check_written_after_the_build_is_never_held_back(self):
        # Condition 2 guards old behavior (pass-to-pass), and a fault the
        # running app showed got a check after the build: that check is
        # committed and shown to the coder, so it asks for no held-back one.
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(MANIFEST.replace(
            "unit | fail-to-pass | failed: unsorted", "unit | pass-to-pass | passed").replace(
            "| S1 | owner only |", CheckManifestTest.BUILT_ROW + "| S1 | owner only |"))
        (self.dir / "acceptance" / "base-run" / "P2.txt").write_text(
            BASE_RUNS["P2.txt"].replace("failed: unsorted", "passed")
            + CheckManifestTest.BUILT_RUN)
        state = json.loads((self.dir / "state.json").read_text())
        state["briefs"] = [{"worker": "acceptance-tester", "n": 2, "mode": "fault"}]
        (self.dir / "state.json").write_text(json.dumps(state))
        held_back_folder(self.dir, ids=("1", "S1"))
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # And holding one back for it is a gap, as for any such condition.
        held_back_folder(self.dir)
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("gap: P2: a held-back check, but the condition has no fail-to-pass",
                      r.stdout)

    def test_a_pass_to_pass_condition_gets_none(self):
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(MANIFEST.replace(
            "unit | fail-to-pass | failed: unsorted", "unit | pass-to-pass | passed"))
        (self.dir / "acceptance" / "base-run" / "P2.txt").write_text(
            BASE_RUNS["P2.txt"].replace("failed: unsorted", "passed"))
        held_back_folder(self.dir, ids=("1", "S1"))
        self.assertEqual(self.check().returncode, 0, self.check().stdout)
        held_back_folder(self.dir)
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("gap: P2: a held-back check, but the condition has no fail-to-pass",
                      r.stdout)

    def test_a_held_back_check_is_under_its_folder_fails_first_and_has_its_own_name(self):
        folder = held_back_folder(self.dir)
        manifest = folder / "HELD_BACK.md"
        good = manifest.read_text()
        manifest.write_text(good.replace(".auto-dev/held-back/checks/c2.test.ts",
                                         "src/sort.acceptance.test.ts"))
        self.assertIn("a held-back check never goes in the repo's test files",
                      self.check().stdout)
        manifest.write_text(good.replace(HELD_BACK_NAMES["2"], "sorts earliest first"))
        self.assertIn("is, holds or is part of a committed check's test name",
                      self.check().stdout)
        manifest.write_text(good)
        (folder / "checks" / "c2.test.ts").unlink()
        self.assertIn("gap: P2: its held-back check's file", self.check().stdout)
        (folder / "checks" / "c2.test.ts").write_text("test")
        base = folder / "base-run" / "P2.txt"
        base.write_text(base.read_text().replace("failed: no field", "passed"))
        self.assertIn("gap: P2: its held-back check did not fail on the untouched tree",
                      self.check().stdout)
        base.unlink()
        self.assertIn("gap: P2: held-back/base-run/P2.txt has no Result", self.check().stdout)

    def test_a_held_back_name_cannot_be_taken_for_a_committed_check_s(self):
        folder = held_back_folder(self.dir)
        manifest = folder / "HELD_BACK.md"
        good = manifest.read_text()
        part = "is, holds or is part of a committed check's test name"
        for name, said in (("earliest first", "has fewer than 3 words"),
                           ("SORTS  earliest first", part),
                           ("the list sorts earliest first every time", part)):
            manifest.write_text(good.replace(HELD_BACK_NAMES["2"], name))
            r = self.check()
            self.assertEqual(r.returncode, 1, name + r.stdout)
            self.assertIn(f"gap: P2: its held-back check's test name (`{name}`) {said}",
                          r.stdout)
        # A committed name that is only part of a word is no clash.
        committed = self.dir / "acceptance" / "MANIFEST.md"
        committed.write_text(MANIFEST.replace("sorts earliest first", "list"))
        base = self.dir / "acceptance" / "base-run" / "P2.txt"
        base.write_text(BASE_RUNS["P2.txt"].replace("sorts earliest first", "list"))
        manifest.write_text(good.replace(HELD_BACK_NAMES["2"],
                                         "three todos are listed by date"))
        (folder / "base-run" / "P2.txt").write_text(
            "Commit: abc\nCommand: x\nResult: three todos are listed by date: failed: "
            "x\nOutput:\n x\n")
        self.assertEqual(self.check().returncode, 0, self.check().stdout)
        manifest.write_text(good)  # "three todos list in date order" holds `list`
        self.assertIn("is, holds or is part of a committed check's test name (`list`)",
                      self.check().stdout)
        committed.write_text(MANIFEST)
        base.write_text(BASE_RUNS["P2.txt"])
        # Nor may its file have a committed check file's name.
        manifest.write_text(good.replace("checks/c2.test.ts",
                                         "checks/sort.acceptance.test.ts"))
        (folder / "checks" / "sort.acceptance.test.ts").write_text("test")
        self.assertIn("gap: P2: its held-back check's file has a committed check file's "
                      "name (`sort.acceptance.test.ts`)", self.check().stdout)

    def test_a_test_name_written_as_an_identifier_has_its_words(self):
        folder = held_back_folder(self.dir)
        manifest = folder / "HELD_BACK.md"
        good = manifest.read_text()
        for name in ("TestThreeTodosListInDateOrder", "test_three_todos_list_in_date_order",
                     "three-todos-list-in-date-order", "Todos > list > three in date order",
                     "todos.list: threeInDateOrder", "HTTPListKeepsDateOrder"):
            manifest.write_text(good.replace(HELD_BACK_NAMES["2"], name))
            (folder / "base-run" / "P2.txt").write_text(
                f"Commit: abc\nCommand: x\nResult: {name}: failed: x\nOutput:\n x\n")
            r = self.check()
            self.assertEqual(r.returncode, 0, name + r.stdout)
        # An identifier is compared by its words too.
        clash = ("is, holds or is part of a committed check's test name "
                 "(`sorts earliest first`)")
        for name, said in (("TestSort", "has fewer than 3 words"),
                           ("test_it_sorts_earliest_first", clash)):
            manifest.write_text(good.replace(HELD_BACK_NAMES["2"], name))
            self.assertIn(said, self.check().stdout, name)

    def test_the_committed_manifest_never_lists_a_held_back_check(self):
        held_back_folder(self.dir)
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(MANIFEST.replace(
            "\n\n## Not automatable",
            "\n| 2 | sorted | `.auto-dev/held-back/checks/c2.test.ts` :: \"x\" | Edge | "
            "unit | fail-to-pass | failed: x |\n\n## Not automatable"))
        self.assertIn("a held-back check: it belongs in held-back/HELD_BACK.md only",
                      self.check().stdout)

    def test_the_folder_is_read_where_the_pipeline_keeps_it(self):
        folder = held_back_folder(self.dir)
        from lib import held_back
        state = json.loads((self.dir / "state.json").read_text())
        os.environ["AUTO_DEV_HELD_BACK_DIR"] = self.env["AUTO_DEV_HELD_BACK_DIR"]
        self.addCleanup(os.environ.pop, "AUTO_DEV_HELD_BACK_DIR", None)
        self.assertIsNone(held_back.hide(self.dir, state))
        self.assertFalse(folder.exists())
        self.assertTrue((held_back.stash_dir(state) / "HELD_BACK.md").is_file())
        self.assertEqual(self.check().returncode, 0, self.check().stdout)
        self.assertIsNone(held_back.restore(self.dir, state))
        self.assertTrue((folder / "checks" / "c2.test.ts").is_file())
        self.assertFalse(held_back.stash_dir(state).exists())

    def moves(self):
        """lib.held_back with this test's store, and the run's state."""
        from lib import held_back
        os.environ["AUTO_DEV_HELD_BACK_DIR"] = self.env["AUTO_DEV_HELD_BACK_DIR"]
        self.addCleanup(os.environ.pop, "AUTO_DEV_HELD_BACK_DIR", None)
        return held_back, json.loads((self.dir / "state.json").read_text())

    def test_a_move_cut_short_never_shadows_or_replaces_the_whole_copy(self):
        held_back, state = self.moves()
        folder = held_back_folder(self.dir)
        self.assertIsNone(held_back.hide(self.dir, state))
        store = held_back.stash_dir(state)
        self.assertTrue(held_back.complete(store))
        # A hide that died while deleting the source: a partial folder, with
        # no marker, is left in the worktree beside the whole stored copy.
        held_back_folder(self.dir, ids=("1",))
        self.assertFalse(held_back.marked(folder))
        self.assertEqual(held_back.where(self.dir, state), store)
        self.assertEqual(self.check().returncode, 0, self.check().stdout)  # reads the store
        # The next hide keeps the stored copy and deletes the leftover.
        self.assertIsNone(held_back.hide(self.dir, state))
        self.assertFalse(folder.exists())
        self.assertTrue((store / "checks" / "c2.test.ts").is_file())
        # And a restore replaces such a leftover with the whole copy.
        held_back_folder(self.dir, ids=("1",))
        self.assertIsNone(held_back.restore(self.dir, state))
        self.assertTrue(held_back.complete(folder))
        self.assertTrue((folder / "checks" / "c2.test.ts").is_file())
        self.assertFalse(store.exists())
        # A restore that died before it deleted the store: both are whole, and
        # the worktree's copy, which the worker may have changed, is the one kept.
        self.assertIsNone(held_back.hide(self.dir, state))
        import shutil as sh
        sh.copytree(store, folder)
        (folder / "checks" / "c2.test.ts").write_text("test, repaired")
        self.assertEqual(held_back.where(self.dir, state), folder)
        self.assertIsNone(held_back.restore(self.dir, state))
        self.assertIsNone(held_back.hide(self.dir, state))
        self.assertEqual((store / "checks" / "c2.test.ts").read_text(), "test, repaired")
        # A copy that died before its marker was written is never put back.
        sh.rmtree(store)
        half = store.with_name(store.name + ".new")
        half.mkdir(parents=True)
        (half / "HELD_BACK.md").write_text("half")
        self.assertIsNone(held_back.restore(self.dir, state))
        self.assertFalse(folder.exists())
        self.assertIsNone(held_back.where(self.dir, state))

    def test_a_folder_that_cannot_be_moved_stays_and_says_so(self):
        held_back, state = self.moves()
        folder = held_back_folder(self.dir)
        blocker = self.tmp / "a-file"
        blocker.write_text("x")
        os.environ["AUTO_DEV_HELD_BACK_DIR"] = str(blocker / "store")
        self.assertTrue(held_back.hide(self.dir, state))
        self.assertTrue((folder / "checks" / "c2.test.ts").is_file())
        with self.assertRaises(held_back.NotMoved):
            held_back.note_brief({**state, "held_back": {}}, self.dir, "coder", 1)

    def test_a_held_back_check_judged_wrong_goes_to_repair_by_its_condition(self):
        self.spec_eval(v2="partial",
                       defective="held-back check for condition 2: it asserts an order "
                                 "the condition does not give")
        r = autodev("eval-status", "--dir", self.dir, env=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("REPAIR", r.stdout)
        self.assertIn("repair: P2", r.stdout)


class CheckManifestTest(ArtifactCase):
    def test_not_re_run_for_a_repair_needs_a_check_a_tests_commit_holds(self):
        (self.dir / "acceptance" / "base-run" / "P2.txt").write_text(
            BASE_RUNS["P2.txt"].replace("failed: unsorted", "not re-run (repair)"))
        r = self.cmd("check-manifest")  # a new check: it never ran on the old code
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no tests commit holds it", r.stdout)
        (self.dir / "state.json").write_text(json.dumps({
            "schema": 5, "worktree": str(self.tmp),
            "tests_commits": [{"sha": "abc", "paths": ["src/sort.acceptance.test.ts"]}]}))
        r = self.cmd("check-manifest")  # repaired: committed before, so it ran then
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    BUILT_ROW = ('| 2 | sorted | `src/sort.acceptance.test.ts` :: "lists them sorted" | '
                 "Other: the list is sorted | integration | fail-to-pass | failed on the "
                 "built code: the list is unsorted |\n")
    BUILT_RUN = ("Commit: def\nCommand: npx vitest run\nResult: lists them sorted: failed "
                 "on the built code: the list is unsorted\nOutput:\n x\n")

    def test_failed_on_the_built_code_is_only_for_a_check_fault_mode_wrote(self):
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        base = self.dir / "acceptance" / "base-run" / "P2.txt"
        manifest.write_text(MANIFEST.replace("| S1 | owner only |",
                                             self.BUILT_ROW + "| S1 | owner only |"))
        base.write_text(BASE_RUNS["P2.txt"] + self.BUILT_RUN)
        r = self.cmd("check-manifest")  # written before the code: it ran on the old tree
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("`lists them sorted` says `failed on the built code`, but no "
                      "acceptance tester ran in fault mode", r.stdout)
        (self.dir / "state.json").write_text(json.dumps({
            "schema": 5, "worktree": str(self.tmp),
            "briefs": [{"worker": "acceptance-tester", "n": 2, "mode": "fault"}]}))
        r = self.cmd("check-manifest")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # MANIFEST.md and the base run say the same of it: never a plain
        # `failed`, which says the untouched tree.
        base.write_text(BASE_RUNS["P2.txt"] + self.BUILT_RUN.replace(
            "failed on the built code", "failed"))
        r = self.cmd("check-manifest")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("MANIFEST.md's Base run and base-run/P2.txt disagree", r.stdout)

    def test_a_fault_no_test_reaches_is_a_row_of_its_own_under_not_automatable(self):
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(MANIFEST.replace(
            "## Not automatable\nNone.", "## Not automatable\n"
            "| # | Condition | Why no check can drive it | Proxy a verifier can run |\n"
            "|---|-----------|---------------------------|--------------------------|\n"
            "| 2 (Running) | the list is sorted | only the started app wires it | "
            "`autodev.py app do --condition 2 --via cli -- list` |"))
        r = self.cmd("check-manifest")  # condition 2 keeps its checks, and its Edge rule
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK: 3 condition(s)", r.stdout)

    def test_complete_manifest_passes(self):
        r = self.cmd("check-manifest")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK: 3 condition(s)", r.stdout)

    def test_the_command_the_tester_is_given_in_write_mode_finds_a_gap(self):
        # The tester runs check-manifest itself before it returns, as written in
        # its agent file, so a gap costs a fix there instead of a re-spawn. Only
        # write mode: `next` runs the check after no other mode.
        agent = (Path(__file__).resolve().parents[1] / "agents" / "acceptance-tester.md")
        text = " ".join(agent.read_text().split())
        write = text.split("## Mode: write", 1)[1].split("## Mode: repair", 1)[0]
        found = re.search(r"`(python3 \{\{skill_dir\}\}/scripts/autodev\.py "
                          r"check-manifest[^`]*)`", write)
        self.assertIsNotNone(found, "write mode gives no check-manifest command")
        self.assertEqual(text.count("autodev.py check-manifest"), 1)
        command = found.group(1)
        argv = command.replace("{{skill_dir}}", str(SCRIPTS.parent)) \
                      .replace("{{artifact_dir}}", str(self.dir)).split()
        self.assertEqual(argv[:2], ["python3", str(AUTODEV)])
        def run():
            return subprocess.run([sys.executable, *argv[1:]], capture_output=True,
                                  text=True, cwd=self.tmp, check=False)
        r = run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        (self.dir / "acceptance" / "base-run" / "P2.txt").unlink()
        r = run()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("gap: P2:", r.stdout)

    def test_a_check_file_not_in_the_worktree_is_a_gap(self):
        (self.tmp / "src" / "sort.acceptance.test.ts").unlink()
        r = self.cmd("check-manifest")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("gap: P2: src/sort.acceptance.test.ts is not in the worktree", r.stdout)
        self.assertFalse((self.dir / "acceptance" / "files").exists())

    def test_each_gap_is_named(self):
        manifest = MANIFEST.replace(
            '| 1 | due date shown | `src/due.acceptance.test.ts` :: "rejects an invalid date" '
            '| Edge | integration | fail-to-pass | failed: 200 |\n', "")
        manifest = manifest.replace("| owner only | `src/due.acceptance.test.ts` :: \"owner "
                                    "only\" | Example | integration |",
                                    "| owner only | `src/due.acceptance.test.ts` :: \"owner "
                                    "only\" | Example | unit |")
        self.write("acceptance/MANIFEST.md", manifest)
        (self.dir / "acceptance" / "base-run" / "P2.txt").unlink()
        r = self.cmd("check-manifest")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("1: its Edge has no check", r.stdout)
        self.assertIn("PS1: a check is unit, below Verify by integration", r.stdout)
        self.assertIn("P2: no base-run/P2.txt", r.stdout)
        self.assertIn("respawn: P1, P2, PS1", r.stdout)

    def test_a_pass_to_pass_check_must_have_passed(self):
        self.write("acceptance/MANIFEST.md", MANIFEST.replace(
            "| Example | unit | fail-to-pass | failed: unsorted |",
            "| Example | unit | pass-to-pass | failed: unsorted |"))
        r = self.cmd("check-manifest")
        self.assertEqual(r.returncode, 1)
        self.assertIn("pass-to-pass but did not pass", r.stdout)

    PROPERTY_ROW = ('| 2 | sorted | `src/sort.acceptance.test.ts` :: "any list comes back '
                    'in date order" | Property: every list is sorted, edge dates included '
                    '| unit | fail-to-pass | failed: unsorted |\n')
    EXAMPLE_ROW = ('| 2 | sorted | `src/sort.acceptance.test.ts` :: "sorts earliest first" '
                   '| Example | unit | fail-to-pass | failed: unsorted |\n')

    def with_property_row(self, library="`prop-lib`", keep_example=True):
        self.assertIn(self.EXAMPLE_ROW, MANIFEST)
        self.write("acceptance/MANIFEST.md", MANIFEST.replace(
            self.EXAMPLE_ROW, (self.EXAMPLE_ROW if keep_example else "") + self.PROPERTY_ROW))
        self.write("acceptance/base-run/P2.txt", BASE_RUNS["P2.txt"].replace(
            "Output:", "any list comes back in date order: failed: unsorted\nOutput:"))
        line = "" if library is None else f"- **Property testing:** {library}\n"
        self.write("profile.md", f"# Project profile\n\n{line}")
        return self.cmd("check-manifest")

    def test_a_property_check_beside_the_example_check_passes(self):
        r = self.with_property_row()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_property_check_alone_is_a_gap(self):
        r = self.with_property_row(keep_example=False)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("gap: P2: its only checks are property-based", r.stdout)

    def test_a_decorated_property_cell_is_still_a_property_row(self):
        for cell in ("`Property: every list is sorted`", "**Property**: every list",
                     " _property_: every list"):
            self.PROPERTY_ROW = CheckManifestTest.PROPERTY_ROW.replace(
                "Property: every list is sorted, edge dates included", cell)
            r = self.with_property_row(keep_example=False)
            self.assertEqual(r.returncode, 1, cell + r.stdout + r.stderr)
            self.assertIn("gap: P2: its only checks are property-based", r.stdout, cell)
            r = self.with_property_row(library=None)
            self.assertIn("gap: P2: a Property check, but the profile names no",
                          r.stdout, cell)

    def test_a_property_part_beside_another_part_is_a_gap(self):
        self.PROPERTY_ROW = CheckManifestTest.PROPERTY_ROW.replace(
            "Property: every list", "Example, `Property`: every list")
        r = self.with_property_row(keep_example=False)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("gap: P2: a check's Covers names Property beside another part",
                      r.stdout)
        self.assertNotIn("its only checks are property-based", r.stdout)

    def test_a_property_check_does_not_cover_the_edge(self):
        # Its invariant names "edge dates", which is not the condition's Edge.
        self.write("PLAN.md", PLAN.replace(
            "   - Edge: none — every todo has a place in the order",
            "   - Edge: two todos due the same day keep their order"))
        r = self.with_property_row()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("gap: P2: its Edge has no check", r.stdout)

    def test_a_property_check_needs_a_library_in_the_profile(self):
        for library in ("none — none in profile", None):  # None: no profile.md line
            r = self.with_property_row(library=library)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("gap: P2: a Property check, but the profile names no", r.stdout)

    def test_missing_spec_cannot_run(self):
        (self.dir / "PLAN.md").unlink()
        self.assertEqual(self.cmd("check-manifest").returncode, 2)


    def test_a_fail_to_pass_check_that_passed_is_a_gap(self):
        self.write("acceptance/base-run/P2.txt", "Commit: abc\nCommand: npx vitest run\n"
                   "Result: sorts earliest first: passed\nOutput:\n x\n")
        r = self.cmd("check-manifest")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("2: `sorts earliest first` is fail-to-pass but did not fail", r.stdout)

    def test_an_exact_result_name_wins_over_a_longer_one(self):
        self.write("acceptance/base-run/P1.txt", "Commit: abc\nCommand: npx vitest run\n"
                   "Result: rejects an invalid date twice: passed\n"
                   "shows the due date: failed: no field\n"
                   "rejects an invalid date: failed: got 200\nOutput:\n x\n")
        r = self.cmd("check-manifest")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_two_longer_result_names_are_no_result(self):
        self.write("acceptance/base-run/P1.txt", "Commit: abc\nCommand: npx vitest run\n"
                   "Result: shows the due date: failed: no field\n"
                   "rejects an invalid date twice: failed: got 200\n"
                   "rejects an invalid date again: failed: got 200\nOutput:\n x\n")
        r = self.cmd("check-manifest")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no Result for `rejects an invalid date`", r.stdout)

    def test_the_first_level_named_in_verify_by_counts(self):
        # Example in TypeScript: the unit check satisfies "unit", although the
        # Verify by line also names the integration layer it mocks.
        self.write("PLAN.md", PLAN.replace(
            "   - Verify by: unit",
            "   - Verify by: unit — the integration layer is mocked"))
        r = self.cmd("check-manifest")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class EvalStatusTest(ArtifactCase):
    def test_all_met(self):
        self.spec_eval()
        r = self.cmd("eval-status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("ALL_MET"), r.stdout)
        self.assertIn("survivor: M2", r.stdout)

    def test_unmet_and_unjustified_are_corrections(self):
        self.spec_eval(v1="unmet", judgment="Unjustified")
        r = self.cmd("eval-status")
        self.assertTrue(r.stdout.startswith("CORRECT"), r.stdout)
        self.assertIn("condition P1 unmet", r.stdout)
        self.assertIn("integrity REMOVED_ASSERTION", r.stdout)

    def test_partial_only_from_a_defective_check_is_a_repair(self):
        self.spec_eval(v2="partial", e2="its only check is defective (too weak)",
                       defective="`src/sort.acceptance.test.ts` too weak for its Edge")
        r = self.cmd("eval-status")
        self.assertTrue(r.stdout.startswith("REPAIR"), r.stdout)
        self.assertIn("repair: P2", r.stdout)

    FAULTS = "\n## Faults the running system showed\n{}\n\n## Unresolved"

    def running_eval(self, faults, v1="unmet", level="running system", **kw):
        """SPEC_EVAL.md with condition 1 at `level` and the faults section."""
        self.spec_eval(v1=v1, **kw)
        path = self.dir / "SPEC_EVAL.md"
        row = f"| 1 | due date shown | {v1} | Strong | integration |"
        text = path.read_text()
        self.assertIn(row, text)
        path.write_text(text.replace(row, row.replace("integration", level)).replace(
            "\n## Unresolved", self.FAULTS.format(faults)))

    def test_a_fault_the_running_app_showed_is_named_for_the_tester(self):
        self.running_eval("- 1: the list shows no due date; the condition says it does.\n"
                          "  Its checks pass.")
        r = self.cmd("eval-status")
        self.assertTrue(r.stdout.startswith("CORRECT"), r.stdout)
        self.assertIn("condition P1 unmet", r.stdout)
        self.assertIn("  fault: P1\n", r.stdout)
        # Only an open condition the report says was exercised in the app: not
        # one checked by tests alone, not one met, and not one whose check is
        # defective (that is a repair).
        for kw in ({"level": "integration"}, {"v1": "met"},
                   {"defective": '`src/due.acceptance.test.ts` :: "shows the due date" is too '
                                 "weak"}):
            self.running_eval("- 1: the list shows no due date", **kw)
            r = self.cmd("eval-status")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("fault:", r.stdout, kw)
        # No fault listed (or a report from before the section existed): none.
        self.running_eval("None.")
        self.assertNotIn("fault:", self.cmd("eval-status").stdout)
        self.spec_eval(v1="unmet")
        self.assertNotIn("fault:", self.cmd("eval-status").stdout)

    def test_evidence_saying_not_defective_is_a_correction(self):
        self.spec_eval(v2="unmet", e2="the check is not defective; the list is unsorted")
        r = self.cmd("eval-status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("CORRECT"), r.stdout)
        self.assertIn("condition P2 unmet", r.stdout)
        self.assertNotIn("repair:", r.stdout)

    def test_a_partial_condition_whose_check_is_listed_defective_is_a_repair(self):
        self.spec_eval(v2="partial", e2="Weak: only a run of the list",
                       defective='- `src/sort.acceptance.test.ts` :: "sorts earliest '
                                 'first" asserts nothing about the order')
        r = self.cmd("eval-status")
        self.assertTrue(r.stdout.startswith("REPAIR"), r.stdout)
        self.assertIn("repair: P2", r.stdout)

    def test_a_check_named_in_a_shared_file_is_matched_by_its_name(self):
        self.spec_eval(v1="partial", defective='- `src/due.acceptance.test.ts` :: '
                                               '"rejects an invalid date" sends no date')
        r = self.cmd("eval-status")
        self.assertTrue(r.stdout.startswith("REPAIR"), r.stdout)
        self.assertIn("repair: P1", r.stdout)

    def set_s1(self, verdict):
        path = self.dir / "SPEC_EVAL.md"
        path.write_text(path.read_text().replace(
            "| S1 | owner only | met | Strong | integration | acceptance passed |",
            f"| S1 | owner only | {verdict} | Strong | integration | acceptance check "
            "failed: got 200 |"))

    def test_a_name_in_another_entrys_prose_is_not_a_listing(self):
        # "owner only" (S1's check) appears only in condition 1's entry's reason.
        self.spec_eval(v1="partial", defective='- `src/due.acceptance.test.ts` :: "shows '
                                               'the due date" passes for any user, not '
                                               'the owner only')
        self.set_s1("unmet")
        r = self.cmd("eval-status")
        self.assertTrue(r.stdout.startswith("CORRECT"), r.stdout)
        self.assertIn("repair: P1\n", r.stdout)
        self.assertIn("condition PS1 unmet", r.stdout)
        self.assertNotIn("condition P1 partial", r.stdout)

    def test_a_check_name_that_prefixes_another_does_not_collide(self):
        self.write("acceptance/MANIFEST.md", MANIFEST.replace(
            '`src/due.acceptance.test.ts` :: "owner only"',
            '`src/due.acceptance.test.ts` :: "rejects an invalid date after trim"'))
        self.spec_eval(v1="partial", defective='- `src/due.acceptance.test.ts` :: '
                                               '"rejects an invalid date after trim" '
                                               'checks no owner')
        self.set_s1("partial")
        r = self.cmd("eval-status")
        self.assertTrue(r.stdout.startswith("CORRECT"), r.stdout)
        self.assertIn("repair: PS1\n", r.stdout)
        self.assertIn("condition P1 partial", r.stdout)

    def test_an_unmet_condition_with_a_defective_check_is_also_corrected(self):
        self.spec_eval(v2="unmet", e2="acceptance check failed: unsorted",
                       defective='- `src/sort.acceptance.test.ts` :: "sorts earliest '
                                 'first" asserts an order PLAN.md does not give')
        r = self.cmd("eval-status")
        self.assertTrue(r.stdout.startswith("CORRECT"), r.stdout)
        self.assertIn("repair: P2", r.stdout)
        self.assertIn("condition P2 unmet", r.stdout)

    def test_a_defective_check_of_a_met_condition_is_all_met(self):
        self.spec_eval(defective='- `src/sort.acceptance.test.ts` :: "sorts earliest '
                                 'first" is too weak')
        r = self.cmd("eval-status")
        self.assertTrue(r.stdout.startswith("ALL_MET"), r.stdout)

    def test_an_escaped_pipe_in_a_code_span_keeps_the_columns(self):
        self.spec_eval()
        path = self.dir / "SPEC_EVAL.md"
        path.write_text(path.read_text().replace("`a < b` → `a <= b`",
                                                 "`a \\|\\| b` → `a && b`"))
        r = self.cmd("eval-status")
        self.assertIn("survivor: M2 | `src/sort.ts:4` | `a || b` → `a && b` | — | "
                      "Equivalent", r.stdout)

    def test_mutation_left_changes_stops(self):
        r = self.cmd("eval-status", "--mutation-left-changes")
        self.assertTrue(r.stdout.startswith("STOP"), r.stdout)

    def test_a_missing_condition_row_is_malformed(self):
        self.spec_eval()
        path = self.dir / "SPEC_EVAL.md"
        path.write_text("\n".join(ln for ln in path.read_text().splitlines()
                                  if not ln.startswith("| S1 |")))
        r = self.cmd("eval-status")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no row for condition(s) PS1", r.stderr)


class SecurityReviewerTest(ArtifactCase):
    def test_no_spec_cannot_run(self):
        (self.dir / "PLAN.md").unlink()
        r = self.cmd("security-reviewer")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("PLAN.md does not exist", r.stderr)

    def test_a_spec_without_conditions_is_malformed(self):
        (self.dir / "PLAN.md").write_text("# Spec\n\nNo conditions here.\n")
        r = self.cmd("security-reviewer")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("MALFORMED", r.stderr)

    def test_one_reviewer_with_or_without_security_criteria(self):
        r = self.cmd("security-reviewer")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("AGENT: auto-dev:security-reviewer\n", r.stdout)
        self.assertIn("criteria: 1", r.stdout)
        spec = self.dir / "PLAN.md"
        spec.write_text(spec.read_text().split("## Security/Compliance criteria")[0])
        r = self.cmd("security-reviewer")
        self.assertIn("AGENT: auto-dev:security-reviewer\n", r.stdout)
        self.assertIn("criteria: 0", r.stdout)


class VotesTest(ArtifactCase):
    def setUp(self):
        super().setUp()
        self.write("CODE_REVIEW.md", CODE_REVIEW.format(tree="0" * 40))
        for k in (1, 2, 3):
            self.write(f"review/pass-1/R{k}.md", f"# Code review R{k}\n\n## Findings\nnone\n")

    def test_plan_names_each_slot_that_did_not_raise_the_finding(self):
        r = self.cmd("votes", "--plan")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("spawn: R1: C6", r.stdout)
        self.assertIn("spawn: R2: C4", r.stdout)
        self.assertIn("spawn: R3: C4, C6", r.stdout)

    def test_a_failed_slot_never_votes(self):
        (self.dir / "review" / "pass-1" / "R3.md").unlink()
        r = self.cmd("votes", "--plan")
        self.assertNotIn("R3", r.stdout)

    def test_apply_moves_findings_and_recounts(self):
        table = "| Finding | Vote | Reason |\n|---|---|---|\n"
        self.write("review/pass-1/VOTES-R1.md", table + "| C6 | disagree | schema rejects it |\n")
        self.write("review/pass-1/VOTES-R2.md", table + "| C4 | agree | unguarded |\n")
        self.write("review/pass-1/VOTES-R3.md", table + "| C4 | disagree | guarded |\n"
                                                        "| C6 | disagree | fine |\n")
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.dir / "CODE_REVIEW.md").read_text()
        self.assertIn("| C4 | empty list indexed | `src/list.ts:42` | correctness | 2/3 "
                      "(re-vote) | Medium | open |", text)
        self.assertIn("| C6 | blank title saved | `src/save.ts:18` | tests | 1/3 (re-vote) "
                      "| Low |", text)
        self.assertIn("**Overall confidence: Medium**", text)
        self.assertIn("must-fix decided 2–1: C4", text)
        self.assertIn("Must-fix: 2 open · 0 fixed   ·   Advisory: 1", text)
        pending = text.split("## Pending re-vote")[1].split("### C4")[0]
        self.assertNotIn("| C4 |", pending)
        corrections = (self.dir / "review" / "pass-1" / "corrections.md").read_text()
        self.assertIn("1. C4: in `src/list.ts`, return an empty page", corrections)
        self.assertNotIn("C6", corrections)

    def test_apply_needs_a_required_change_for_new_must_fix(self):
        path = self.dir / "CODE_REVIEW.md"
        path.write_text(path.read_text().replace(
            "Required change: in `src/list.ts`", "Note: in `src/list.ts`"))
        corrections = self.write("review/pass-1/corrections.md",
                                 "# Required changes\n1. C1: guard the null due date\n")
        before = path.read_bytes(), corrections.read_bytes()
        self.promote_c4()
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no `Required change:` line", r.stderr)
        # Nothing is written: neither file changes.
        self.assertEqual((path.read_bytes(), corrections.read_bytes()), before)

    def test_an_empty_required_change_does_not_take_the_next_line(self):
        path = self.dir / "CODE_REVIEW.md"
        path.write_text(path.read_text().replace(
            "Required change: in `src/list.ts`, return an empty page when there are no "
            "todos instead of reading the first item", "Required change:"))
        before = path.read_bytes()
        self.promote_c4()
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no `Required change:` line", r.stderr)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.dir / "review" / "pass-1" / "corrections.md").exists())

    def promote_c4(self):
        """Votes that make C4 must-fix and leave C6 advisory."""
        self.votes(R1=[("C6", "disagree")], R2=[("C4", "agree")],
                   R3=[("C4", "agree"), ("C6", "disagree")])

    def corrections(self):
        return (self.dir / "review" / "pass-1" / "corrections.md").read_text()

    def test_apply_continues_an_existing_corrections_file(self):
        for name, existing, number in (
                ("numbered", ("# Required changes\n1. C1: guard the null due date\n"
                              "   Where: `src/sort.ts:4`\n"), 2),
                ("indented numbered", "# Required changes\n  1. C1: guard it\n", 2),
                ("None.", "# Required changes\nNone.\n", 1),
                ("indented None.", "# Required changes\n  None.\n", 1)):
            with self.subTest(name):
                self.write("CODE_REVIEW.md", CODE_REVIEW.format(tree="0" * 40))
                self.write("review/pass-1/corrections.md", existing)
                self.promote_c4()
                r = self.cmd("votes", "--apply")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                text = self.corrections()
                self.assertIn(f"\n{number}. C4: in `src/list.ts`", text)
                self.assertNotIn("None.", text)
                self.assertTrue(text.startswith(existing.replace("None.", "").rstrip()))

    def test_entry_copies_where_now_and_test(self):
        path = self.dir / "CODE_REVIEW.md"
        path.write_text(path.read_text().replace(
            "Judge: confirmed; nothing guards the empty list.",
            "Judge: confirmed; nothing guards the empty list.\n"
            "Where: `src/list.ts:40-44`\n"
            "Test: listing with no todos returns an empty page"))
        self.promote_c4()
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1. C4: in `src/list.ts`, return an empty page when there are no "
                      "todos instead of reading the first item\n"
                      "   Where: `src/list.ts:40-44`\n"
                      "   Now: `GET /todos` with no todos → `src/list.ts:42` reads "
                      "`items[0].id`\n"
                      "   Test: listing with no todos returns an empty page\n",
                      self.corrections())

    def test_entry_falls_back_to_the_rows_location(self):
        self.promote_c4()
        self.assertEqual(self.cmd("votes", "--apply").returncode, 0)
        self.assertIn("   Where: `src/list.ts:42`\n", self.corrections())

    def test_a_promoted_acceptance_check_goes_to_the_tester(self):
        path = self.dir / "CODE_REVIEW.md"
        path.write_text(path.read_text().replace(
            "| C4 | empty list indexed | `src/list.ts:42` | correctness | R1 |",
            "| C4 | check asserts the wrong status | `src/list.acceptance.test.ts:9` | "
            "acceptance-check | R1 |"))
        self.votes(R1=[("C6", "agree")], R2=[("C4", "agree")],
                   R3=[("C4", "agree"), ("C6", "disagree")])
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2 must-fix (1 acceptance-check), 0 advisory", r.stdout)
        self.assertIn("must_fix: C6\n", r.stdout)
        self.assertIn("acceptance_check: C4\n", r.stdout)
        text = self.corrections()
        self.assertIn("1. C6: in `src/save.ts`", text)
        self.assertNotIn("C4", text)
        self.assertIn("| C4 | check asserts the wrong status | "
                      "`src/list.acceptance.test.ts:9` | acceptance-check | 3/3 (re-vote) "
                      "| Medium | open |", path.read_text())

    def test_apply_refuses_a_missing_vote(self):
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no re-vote recorded", r.stderr)


    def votes(self, **files):
        table = "| Finding | Vote | Reason |\n|---|---|---|\n"
        for slot, rows in files.items():
            self.write(f"review/pass-1/VOTES-{slot}.md", table + "".join(
                f"| {fid} | {vote} | why |\n" for fid, vote in rows))

    def test_apply_refuses_a_missing_planned_votes_file(self):
        # R3 voted on C6, but R1 (also planned for C6) wrote nothing.
        self.votes(R2=[("C4", "agree")], R3=[("C4", "disagree"), ("C6", "agree")])
        before = (self.dir / "CODE_REVIEW.md").read_text()
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("C6 (R1: no VOTES-R1.md)", r.stderr)
        self.assertEqual((self.dir / "CODE_REVIEW.md").read_text(), before)

    def test_a_duplicate_agree_counts_once(self):
        self.votes(R1=[("C6", "disagree")], R2=[("C4", "agree"), ("C4", "agree")],
                   R3=[("C4", "disagree"), ("C6", "disagree")])
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("| C4 | empty list indexed | `src/list.ts:42` | correctness | 2/3 "
                      "(re-vote) | Medium | open |", (self.dir / "CODE_REVIEW.md").read_text())

    def test_the_raisers_own_vote_is_ignored(self):
        # R1 raised C4; its agree must not count as a second vote.
        self.votes(R1=[("C4", "agree"), ("C6", "disagree")], R2=[("C4", "disagree")],
                   R3=[("C4", "disagree"), ("C6", "disagree")])
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 must-fix, 2 advisory", r.stdout)

    def test_a_bad_vote_value_is_malformed(self):
        self.votes(R1=[("C6", "disagree")], R2=[("C4", "maybe")],
                   R3=[("C4", "disagree"), ("C6", "disagree")])
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 1)
        self.assertIn("MALFORMED", r.stderr)

    def all_disagree(self):
        self.votes(R1=[("C6", "disagree")], R2=[("C4", "disagree")],
                   R3=[("C4", "disagree"), ("C6", "disagree")])

    def test_an_unparseable_confidence_line_is_malformed(self):
        self.write("CODE_REVIEW.md", CODE_REVIEW.format(tree="0" * 40).replace(
            "reviewers finished: 3/3; coverage: full", "three reviewers, all files"))
        self.all_disagree()
        before = (self.dir / "CODE_REVIEW.md").read_text()
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("reviewers finished", r.stderr)
        self.assertEqual((self.dir / "CODE_REVIEW.md").read_text(), before)

    def test_a_hyphen_in_decided_2_1_keeps_the_earlier_ids(self):
        self.write("CODE_REVIEW.md", CODE_REVIEW.format(tree="0" * 40).replace(
            "must-fix decided 2–1: none", "must-fix decided 2-1: C1"))
        self.all_disagree()
        r = self.cmd("votes", "--apply")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("must-fix decided 2–1: C1", (self.dir / "CODE_REVIEW.md").read_text())


# The codes a run knows, and what each is, for CodeTagTest.
KNOWN_CODES = {"C1": "null due date crashes sort", "P2": "the list sorts by due date",
               "D1": "a deviation", "C4": "the export drops a newline"}


class CodeTagTest(unittest.TestCase):
    """What the user is shown writes a code with its # (gate_view.tag); what
    they answer gets a key line only for a code they plainly meant
    (gate_view.answer_key)."""

    KNOWN = KNOWN_CODES

    def setUp(self):
        from lib import gate_view
        self.gv = gate_view

    def test_tag_writes_each_known_code_once_with_its_hash(self):
        tag = self.gv.tag
        self.assertEqual(tag("D1: fix C1 and #P2, then C1 again", self.KNOWN),
                         "#D1: fix #C1 and #P2, then #C1 again")
        self.assertEqual(tag("(C1), C1, P2.", self.KNOWN), "(#C1), #C1, #P2.")
        # Already tagged: never a second #, and tagging twice changes nothing.
        once = tag("#C1 and C1", self.KNOWN)
        self.assertEqual(once, "#C1 and #C1")
        self.assertEqual(tag(once, self.KNOWN), once)

    def test_tag_leaves_unknown_look_alikes_backticks_and_paths_alone(self):
        tag = self.gv.tag
        # S3 is no code this run knows: an S3 bucket stays one.
        self.assertEqual(tag("keep it in an S3 bucket, see C1", self.KNOWN),
                         "keep it in an S3 bucket, see #C1")
        self.assertEqual(tag("an S3 bucket", {**self.KNOWN, "S3": "x"}), "an #S3 bucket")
        self.assertEqual(tag("run `grep -n C1 src/P2.ts` for C1", self.KNOWN),
                         "run `grep -n C1 src/P2.ts` for #C1")
        for text in ("see .auto-dev/evidence/base-run/P2.txt", "C1.ts and C1-ish, P2P",
                     "mark triage-C1", "PR #7, Draft PR #None"):
            self.assertEqual(tag(text, self.KNOWN), text)

    def test_answer_key_keys_a_hashed_code_always_and_a_bare_one_only_if_shown(self):
        key = self.gv.answer_key
        # #C4 was not shown, but the # says it is a code.
        self.assertEqual(key("please fix #C4", (self.KNOWN, set())),
                         {"C4": "the export drops a newline"})
        # Bare C4, not shown: it may be any word that looks like one.
        self.assertEqual(key("please fix C4", (self.KNOWN, set())), {})
        # Bare P2, shown: the user named it.
        self.assertEqual(key("keep P2 as is", (self.KNOWN, {"P2"})),
                         {"P2": "the list sorts by due date"})
        # P1 the run knows but did not show: a priority, not a condition.
        self.assertEqual(key("this is a P1 priority",
                             ({**self.KNOWN, "P1": "a condition"}, {"P2"})), {})
        # A code nothing names gets no line, with or without its #.
        self.assertEqual(key("#C9 and C9", (self.KNOWN, {"C9"})), {})


class ReviewAndGateTest(RunCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.init().returncode, 0)
        for name, text in (("PLAN.md", PLAN), ("acceptance/MANIFEST.md", MANIFEST)):
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def cmd(self, *args):
        return self.autodev(*args, "--dir", self.dir)

    def tree(self):
        return subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"),
                               "--print-tree", self.worktree], capture_output=True,
                              text=True, check=True).stdout.strip()

    def reports(self, judgment="Justified"):
        tree = self.tree()
        (self.dir / "lint").mkdir(exist_ok=True)
        (self.dir / "lint" / "TEST.md").write_text(f"# TEST — pass\n\n- **Tree:** {tree}\n")
        (self.dir / "SPEC_EVAL.md").write_text(SPEC_EVAL.format(
            tree=tree, v1="met", v2="met", e2="ran the sort", judgment=judgment,
            defective="None."))
        (self.dir / "CODE_REVIEW.md").write_text(CODE_REVIEW.format(tree=tree))
        (self.dir / "SECURITY_REVIEW.md").write_text(SECURITY_REVIEW.format(tree=tree))

    def test_ready_gate_summary_and_triage_question(self):
        (self.worktree / "app.ts").write_text("export const one = 2;\n")
        self.reports()
        r = self.lib("gate-summary", "--dir", self.dir, "ready", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        summary = "\n".join(out["summary"])
        self.assertIn("Acceptance — 3 met (2 Strong, 1 Adequate)", summary)
        self.assertIn("Test changes: 1 justified", summary)
        self.assertIn("Pre-existing security finding #S2 (Medium) at `src/auth.ts:88`", summary)
        self.assertIn("Codes in this summary:\n  #C1  null due date crashes sort\n"
                      "  #S2  session token not rotated", summary)
        self.assertEqual([q["header"] for q in out["questions"]], ["Gate", "S2"])
        self.assertEqual(out["questions"][0]["options"][0]["label"],
                         "Mark ready for review")

    def assertDecision(self, summary, text):
        """`text` is one of the summary's D items, under its code."""
        self.assertTrue(any(re.fullmatch(r"  #D\d+  " + re.escape(text), ln) for ln in summary),
                        (text, summary))

    def summary(self, gate):
        r = self.lib("gate-summary", "--dir", self.dir, gate, "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        return out["summary"], out["codes"]

    def test_the_post_plan_summary_shows_what_a_person_decides_not_the_whole_plan(self):
        plan = self.dir / "PLAN.md"
        plan.write_text(plan.read_text().replace(
            "## Assumptions\n- none", "## Assumptions\n- Due dates are stored in UTC, "
            "since the ticket names no time zone\n- An empty list shows no header"))
        summary, codes = self.summary("post-plan")
        text = "\n".join(summary)
        self.assertIn("What will be true when it's done (3):", summary)
        self.assertIn("  #P1  A todo can carry a due date that the list shows next to its "
                      "title", summary)
        self.assertIn("  #PS1  Only the owner can set a todo's due date  [security]", summary)
        self.assertIn("Needs your decision (2):", summary)
        self.assertIn("  #D1  Assumption the plan made for you: Due dates are stored in UTC, "
                      "since the ticket names no time zone", summary)
        self.assertIn("  #D2  Assumption the plan made for you: An empty list shows no "
                      "header", summary)
        self.assertIn("  Risk: standard — only the owner may set a due date", summary)
        self.assertIn("  Size: FITS — one field and one sort", summary)
        self.assertIn("    `src/due.ts` — modify: add the due date", summary)
        self.assertIn("  Migrations / config: none", summary)
        # The parts written for the workers stay in PLAN.md.
        for detail in ("A due date on each todo", "add the field", "Example:", "Verify by"):
            self.assertNotIn(detail, text)
        self.assertNotIn("Not checked in the running app", text)  # nothing is built yet
        self.assertEqual(sorted(codes), ["D1", "D2"])
        self.assertTrue(codes["D2"].endswith("An empty list shows no header"))
        # A plan whose only assumption is "none" asks nothing.
        plan.write_text(PLAN)
        summary, codes = self.summary("post-plan")
        self.assertIn("Needs your decision: nothing", summary)
        self.assertEqual(codes, {})

    def test_the_ready_summary_puts_what_needs_a_decision_first_with_names(self):
        (self.worktree / "app.ts").write_text("export const one = 2;\n")
        self.reports()
        path = self.dir / "SPEC_EVAL.md"
        path.write_text(path.read_text().replace(
            "| 2 | sorted | met | Adequate | unit |",
            "| 2 | sorted | met | Adequate | unit — not verified against the running "
            "system: the tests cannot start the app |"))
        summary, codes = self.summary("ready")
        decide = summary.index(next(ln for ln in summary
                                    if ln.startswith("Needs your decision (")))
        unchecked = summary.index("Not checked in the running app (1):")
        checks = summary.index("Checks:")
        self.assertLess(decide, unchecked)
        self.assertLess(unchecked, checks)
        text = "\n".join(summary)
        self.assertIn("Open must-fix finding #C1 at src/sort.ts:4 (code review)", text)
        self.assertIn("Pre-existing security finding #S2 (Medium)", text)
        self.assertIn("  #N1  #P2: not verified against the running system (checked at: "
                      "unit): the tests cannot start the app", summary)
        # The codes stay short in the lines; the key at the end says what each is.
        key = summary.index("Codes in this summary:")
        self.assertGreater(key, checks)
        self.assertEqual(summary[key + 1:key + 4], [
            "  #C1  null due date crashes sort", "  #S2  session token not rotated",
            "  #P2  The list sorts todos by due date with the earliest first"])
        self.assertIn("When you answer, you can name an item by its code (#D2, #P3).", summary)
        # After the run's first gate, the hint goes; the key stays.
        state = json.loads((self.dir / "state.json").read_text())
        state["gates"].append({"gate": "post-plan", "choice": "proceed", "seq": 1})
        (self.dir / "state.json").write_text(json.dumps(state))
        later, _ = self.summary("ready")
        self.assertNotIn("When you answer, you can name an item by its code (#D2, #P3).", later)
        self.assertIn("  #C1  null due date crashes sort", later)
        self.assertNotIn("Task:", "\n".join(later))  # the task was shown at the earlier gates
        self.assertEqual(sorted(k for k in codes if k.startswith("N")), ["N1"])
        for code, item in codes.items():  # each code is listed with what it stands for
            self.assertNotIn("#", item)  # saved bare; only what the user sees has the #
            self.assertIn(f"  #{code}  " + re.sub(r"\b([CPS]\d+)\b", r"#\1", item), summary)

    def test_the_user_s_words_are_kept_with_a_key_to_the_codes_they_name(self):
        self.reports()
        state = json.loads((self.dir / "state.json").read_text())
        state["gate_codes"] = {"gate": "post-plan", "shown": ["C1", "P1", "P2"], "codes": {
            "D1": "Assumption the plan made for you: Due dates are stored in UTC"}}
        (self.dir / "state.json").write_text(json.dumps(state))
        said = "D1 is wrong, use the user's zone; keep P2 as is, and D9 and C1 too. D1 again"
        r = self.cmd("gate", "post-plan", "revise", "--reason", said)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        entry = json.loads((self.dir / "state.json").read_text())["gates"][-1]
        self.assertEqual(entry["reason"], said)  # as the user typed it
        self.assertEqual(entry["key"], {
            "D1": "Assumption the plan made for you: Due dates are stored in UTC",
            "P2": "The list sorts todos by due date with the earliest first",
            "C1": "null due date crashes sort"})
        from lib import gate_view
        self.assertEqual(gate_view.key_text(entry["reason"], entry["key"]), (
            said + "\nCodes in the user's words: #D1 = Assumption the plan made for you: "
            "Due dates are stored in UTC; #P2 = The list sorts todos by due date with the "
            "earliest first; #C1 = null due date crashes sort"))
        # Only codes that summary showed, standing alone, and never for another gate.
        for said in ("keep it in an S3 bucket, see C1.ts and C1-ish code, P2P",
                     "waiting on design"):
            self.cmd("gate", "post-plan", "revise", "--reason", said)
            entry = json.loads((self.dir / "state.json").read_text())["gates"][-1]
            self.assertEqual((entry["reason"], entry.get("key")), (said, None))
        self.cmd("gate", "ready", "hold", "--reason", "D1 waits on design")
        entry = json.loads((self.dir / "state.json").read_text())["gates"][-1]
        self.assertNotIn("key", entry)  # D1 was the plan gate's

    def test_an_answer_at_a_stop_keeps_a_key_to_the_codes_the_stop_showed(self):
        self.reports()
        state = json.loads((self.dir / "state.json").read_text())
        state["stop"] = {"rule": "a spec problem", "kind": "spec-problem",
                         "report": ["The verifier says condition P2 can't be met."]}
        state["gate_codes"] = {"gate": "ready", "shown": [], "codes": {"D1": "a deviation"}}
        (self.dir / "state.json").write_text(json.dumps(state))
        r = self.cmd("override", "fix", "--text", "P2 should sort by title; D1 and C1 too")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        fix = json.loads((self.dir / "state.json").read_text())["overrides"][-1]
        self.assertEqual(fix["text"], "P2 should sort by title; D1 and C1 too")
        self.assertEqual(fix["key"], {
            "P2": "The list sorts todos by due date with the earliest first"})

    def test_the_ready_gate_names_a_condition_not_verified_at_its_level(self):
        (self.worktree / "app.ts").write_text("export const one = 2;\n")
        self.reports()
        path = self.dir / "SPEC_EVAL.md"
        path.write_text(path.read_text().replace(
            "| 2 | sorted | met | Adequate | unit |",
            "| 2 | sorted | met | Adequate | unit — not verified against the running "
            "system: the tests cannot start the app |"))
        r = self.lib("gate-summary", "--dir", self.dir, "ready", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        summary = json.loads(r.stdout)["summary"]
        self.assertIn("  #N1  #P2: not verified against the running system (checked at: "
                      "unit): the tests cannot start the app", summary)
        self.assertNotIn("1 not verified", "\n".join(summary))
        # A condition exercised in the running app is counted, and an app that
        # could not be stopped is said here, where the user reads it.
        path.write_text(path.read_text().replace(
            "| 1 | due date shown | met | Strong | integration |",
            "| 1 | due date shown | met | Strong | running system |"))
        running = self.dir / "evidence" / "running"
        running.mkdir(parents=True)
        (running / "session.json").write_text(json.dumps({
            "id": "s1", "state": "ended", "outcome": "stop_failed", "pgid": 4242,
            "message": "the app could not be stopped: the readiness check still passes"}))
        r = self.lib("gate-summary", "--dir", self.dir, "ready", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        summary = json.loads(r.stdout)["summary"]
        self.assertIn("1 checked against the running system (the built app was used "
                      "through its own interface)", "\n".join(summary))
        self.assertDecision(summary, "The app the run recipe started may still be running: "
                            "the app could not be stopped: the readiness check still passes "
                            "(process group 4242). Stop it by hand.")
        shutil.rmtree(running)
        # A report written before the column existed is still summarized.
        head, rest = path.read_text().split("## Test integrity")
        path.write_text("\n".join(
            "|".join(ln.split("|")[:5] + ln.split("|")[6:]) if ln.startswith("|") else ln
            for ln in head.splitlines()) + "\n## Test integrity" + rest)
        self.assertNotIn("Level", path.read_text())
        r = self.lib("gate-summary", "--dir", self.dir, "ready", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        summary = "\n".join(json.loads(r.stdout)["summary"])
        self.assertIn("Acceptance — 3 met (2 Strong, 1 Adequate)", summary)
        self.assertNotIn("not verified", summary)
        self.assertEqual(self.cmd("eval-status").stdout.split(":")[0], "ALL_MET")

    def test_the_ready_gate_lists_each_behavior_change_no_condition_asked_for(self):
        (self.worktree / "app.ts").write_text("export const one = 2;\n")
        self.reports()
        path = self.dir / "SPEC_EVAL.md"
        report = path.read_text()
        # A report with no such section (written before it existed) lists none.
        r = self.lib("gate-summary", "--dir", self.dir, "ready", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Behavior changes", r.stdout)
        section = "\n## Behavior changes no condition asked for\n"
        for body in ("None: 2 probes ran on the old code and behaved the same.\n",
                     "Not checked: no probe could run on the old code.\n",
                     "- None.\n", "- None: 2 probes ran on the old code.\n",
                     "- Not checked: setup writes to a shared database.\n"):
            path.write_text(report.replace("\n## Unresolved", section + body
                                           + "\n## Unresolved"))
            r = self.lib("gate-summary", "--dir", self.dir, "ready", "--json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("Behavior changes", r.stdout)
        path.write_text(report.replace(
            "\n## Unresolved", section
            + "- Listing todos with none due: before, an empty list; now,\n"
              "  an error. Seen by running `npx vitest run probes/empty.test.ts`.\n"
              "- The export now ends with a newline.\n\n## Unresolved"))
        r = self.lib("gate-summary", "--dir", self.dir, "ready", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        summary = json.loads(r.stdout)["summary"]
        changes = [re.sub(r"^  #D\d+  ", "", ln) for ln in summary
                   if "Behavior change no condition asked for" in ln]
        self.assertEqual(changes, [
            ("Behavior change no condition asked for (the old code behaved "
             "otherwise): Listing todos with none due: before, an empty list; now, an "
             "error. Seen by running `npx vitest run probes/empty.test.ts`. — is it "
             "intended?"),
            ("Behavior change no condition asked for (the old code behaved "
             "otherwise): The export now ends with a newline. — is it intended?")])
        # A change listed beside a "None" line, or continued on an unindented
        # line, is still shown whole: never dropped.
        path.write_text(report.replace(
            "\n## Unresolved", section + "None: 2 probes ran on the old code.\n"
            "- The export now ends\nwith a newline.\n\n## Unresolved"))
        r = self.lib("gate-summary", "--dir", self.dir, "ready", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertDecision(json.loads(r.stdout)["summary"],
                            "Behavior change no condition asked for (the old code behaved "
                            "otherwise): The export now ends with a newline. — is it "
                            "intended?")
        # The conditions' verdicts stand: a change to confirm is not a failure.
        self.assertIn("Acceptance — 3 met (2 Strong, 1 Adequate)", "\n".join(summary))

    def test_the_open_pr_gate_needs_no_review_and_asks_no_triage(self):
        self.reports()
        for name in ("CODE_REVIEW.md", "SECURITY_REVIEW.md"):  # no review has run yet
            (self.dir / name).unlink()
        r = self.lib("gate-summary", "--dir", self.dir, "pr", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        summary = "\n".join(out["summary"])
        self.assertNotIn("Acceptance —", summary)  # the verifier runs on the draft
        self.assertIn("Not verified or reviewed yet", summary)
        self.assertEqual([q["header"] for q in out["questions"]], ["Gate"])
        self.assertEqual(out["questions"][0]["options"][0]["label"], "Open PR")

    def test_ready_gate_refuses_stale_results_and_open_integrity_findings(self):
        self.reports()
        (self.worktree / "app.ts").write_text("export const one = 5;\n")
        r = self.lib("gate-summary", "--dir", self.dir, "ready")
        self.assertEqual(r.returncode, 1)
        self.assertIn("stale", r.stderr)
        self.reports(judgment="Unjustified")
        r = self.lib("gate-summary", "--dir", self.dir, "ready")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Unjustified", r.stderr)

    def stub_git(self, **env):
        """A `git` ahead of the real one on PATH, for this test's autodev runs:
        STUB_GIT_FAIL fails any call whose arguments include it, and
        STUB_GIT_SUBMODULE prints its text for `git submodule`."""
        real = subprocess.run(["sh", "-c", "command -v git"], capture_output=True,
                              text=True, check=True).stdout.strip()
        bin_dir = self.tmp / "stub-bin"
        bin_dir.mkdir()
        stub = bin_dir / "git"
        stub.write_text('#!/bin/sh\n'
                        'if [ -n "$STUB_GIT_FAIL" ]; then\n'
                        '  for a in "$@"; do [ "$a" = "$STUB_GIT_FAIL" ] && '
                        '{ echo "stub: git $* failed" >&2; exit 128; }; done\n'
                        'fi\n'
                        'if [ "$1" = submodule ] && [ -n "$STUB_GIT_SUBMODULE" ]; then\n'
                        '  printf "%s\\n" "$STUB_GIT_SUBMODULE"; exit 0\n'
                        'fi\n'
                        f'exec "{real}" "$@"\n')
        stub.chmod(0o755)
        self.env = {**self.env, **env,
                    "PATH": f"{bin_dir}:{self.env['PATH']}"}

    def test_ready_gate_cannot_run_when_check_fresh_cannot(self):
        self.reports()
        self.stub_git(STUB_GIT_FAIL="-C")  # check-fresh.py runs `git -C <worktree>`
        r = self.lib("gate-summary", "--dir", self.dir, "ready")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("stale", r.stderr)

    def test_ready_gate_cannot_run_when_submodule_foreach_fails(self):
        self.reports()
        self.stub_git(STUB_GIT_FAIL="foreach")
        r = self.lib("gate-summary", "--dir", self.dir, "ready")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("submodule", r.stderr)

    def test_ready_gate_refuses_edits_inside_a_submodule(self):
        self.reports()
        self.stub_git(STUB_GIT_SUBMODULE="Entering 'vendor/lib'\n?? src/generated.ts")
        r = self.lib("gate-summary", "--dir", self.dir, "ready")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("vendor/lib: ?? src/generated.ts", r.stderr)

    def test_ready_gate_asks_about_the_most_severe_findings_for_the_user(self):
        self.reports()
        rows = [("S2", "Medium", "for the user"), ("S3", "Low", "advisory"),
                ("S4", "High", "for the user"), ("S5", "High", "advisory"),
                ("S6", "Medium", "for the user"), ("S7", "Low", "for the user")]
        path = self.dir / "SECURITY_REVIEW.md"
        text = path.read_text().split("| S2 |")[0] + "".join(
            f"| {i} | finding {i} | `src/auth.ts:{n}` | pre-existing | {conf} | confirmed "
            f"| {verdict} | — |\n" for n, (i, conf, verdict) in enumerate(rows))
        path.write_text(text)
        r = self.lib("gate-summary", "--dir", self.dir, "ready", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual([q["header"] for q in out["questions"]],
                         ["Gate", "S4", "S2", "Others"])
        self.assertIn('(#S6 "finding S6", #S7 "finding S7")', out["questions"][3]["question"])
        found = [ln for ln in out["summary"] if "Pre-existing security finding" in ln]
        self.assertEqual([re.search(r"finding #(S\d)", ln).group(1) for ln in found],
                         ["S4", "S2", "S6", "S7"])  # the most severe first, each a decision

    def test_the_main_gate_asks_only_what_is_new_and_lists_the_triage_answers(self):
        self.reports()
        head = subprocess.run(["git", "-C", str(self.worktree), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
        state = json.loads((self.dir / "state.json").read_text())
        state.setdefault("marks", {})["triage-S2"] = {"value": "separate"}
        (self.dir / "state.json").write_text(json.dumps(state))
        view = {"state": "OPEN", "isDraft": False, "headRefOid": head, "reviews": [],
                "url": "https://github.com/acme/app/pull/7", "comments": [],
                "reviewDecision": "REVIEW_REQUIRED", "mergeable": "MERGEABLE",
                "mergeStateStatus": "CLEAN"}
        self.script_gh([{"args": ["pr", "view"], "stdout": json.dumps(view)}])
        r = self.lib("gate-summary", "--dir", self.dir, "main", "--pr", "7", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        summary = out["summary"]
        self.assertDecision(summary, "GitHub's review decision is REVIEW_REQUIRED, and "
                            "nobody has reviewed or commented yet: the merge may be "
                            "refused until someone does")
        self.assertIn("    Pre-existing security finding #S2 at `src/auth.ts:88`: a separate "
                      "PR (your answer at the ready-for-review gate)", summary)
        self.assertIn("  #S2  session token not rotated", summary)
        self.assertNotIn("(asked below)", "\n".join(summary))  # answered at the ready gate
        self.assertEqual([q["header"] for q in out["questions"]], ["Gate"])
        self.assertNotIn("Not checked in the running app", "\n".join(summary))

    def test_a_summary_s_codes_are_the_ones_gate_may_write_out(self):
        (self.worktree / "app.ts").write_text("export const one = 2;\n")
        self.reports()
        r = self.lib("gate-summary", "--dir", self.dir, "ready", "--json")
        codes = json.loads(r.stdout)["codes"]
        self.assertTrue(codes)
        # `next` itself is tested in test_next; here, what it saves is what
        # `gate` reads: the codes and the codes the summary showed.
        from lib import gate_view
        summary = json.loads(r.stdout)["summary"]
        self.assertIn("C1", gate_view.shown(summary))
        self.assertIn("S2", gate_view.shown(summary))

    def test_main_gate_refuses_a_draft(self):
        self.script_gh([{"args": ["pr", "view"], "stdout": json.dumps(
            {"state": "OPEN", "isDraft": True, "headRefOid": "a" * 40})}])
        r = self.lib("gate-summary", "--dir", self.dir, "main", "--pr", "7")
        self.assertEqual(r.returncode, 1)
        self.assertIn("draft", r.stderr)


if __name__ == "__main__":
    unittest.main()

