"""Tests for the helper scripts in skills/auto-dev/scripts/.

Run: python3 -m unittest discover -s tests -v   (from the repo root)

Each test runs a script as a subprocess, the way the pipeline does, and checks
its exit code and output. Git-based tests build a throwaway repo in a temp dir.
"""

import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "auto-dev" / "scripts"

GIT_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}


def run(script, *args, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, env=GIT_ENV, check=False)


class GitRepoCase(unittest.TestCase):
    """A fresh git repo with one commit, in self.repo."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write("src/app.py", "def add(a, b):\n    return a + b\n")
        self.write("tests/test_app.py",
                   "from src.app import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True,
                              text=True, env=GIT_ENV, check=True).stdout

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path


class ExcludeArtifactsTest(GitRepoCase):
    def test_makes_auto_dev_self_ignoring_and_is_idempotent(self):
        for _ in range(2):
            r = run("exclude-artifacts.py", self.repo)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("VERIFIED", r.stdout)
        self.assertEqual((self.repo / ".auto-dev/.gitignore").read_text().strip(), "*")
        (self.repo / ".auto-dev/WORK_LOG.md").write_text("x")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_not_a_git_tree(self):
        r = run("exclude-artifacts.py", self.tmp)
        self.assertEqual(r.returncode, 2)


class CheckStagedTest(GitRepoCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(run("exclude-artifacts.py", self.repo).returncode, 0)
        self.write("src/app.py", "def add(a, b):\n    return b + a\n")

    def test_clean_with_expected_paths(self):
        self.git("add", "src/app.py")
        r = run("check-staged.py", self.repo, "--expect", "src/app.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("CLEAN", r.stdout)

    def test_staged_artifact_fails(self):
        (self.repo / ".auto-dev/PLAN.md").write_text("spec")
        self.git("add", "-f", ".auto-dev/PLAN.md")
        r = run("check-staged.py", self.repo)
        self.assertEqual(r.returncode, 1)
        self.assertIn("STAGED ARTIFACTS", r.stderr)

    def test_extra_and_unstaged_paths_fail(self):
        self.write("src/other.py", "x = 1\n")
        self.git("add", "src/other.py")
        r = run("check-staged.py", self.repo, "--expect", "src/other.py")
        self.assertEqual(r.returncode, 1)  # src/app.py changed but not staged
        self.git("add", "src/app.py")
        r = run("check-staged.py", self.repo, "--expect", "src/app.py")
        self.assertEqual(r.returncode, 1)  # src/other.py staged but not expected

    def test_a_file_name_that_is_not_utf8_is_checked(self):
        name = b"caf\xe9.txt"  # Latin-1
        try:
            with open(os.path.join(os.fsencode(self.repo), name), "wb") as f:
                f.write(b"x\n")
        except OSError as exc:  # macOS APFS refuses names that aren't UTF-8
            self.skipTest(f"this file system refuses the name: {exc}")
        self.git("add", "-A")
        r = run("check-staged.py", self.repo, "--expect", "src/app.py", os.fsdecode(name))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("caf\\xe9.txt", r.stdout)
        r = run("check-staged.py", self.repo, "--expect", "src/app.py")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("EXTRA: 1", r.stderr)
        self.assertIn("caf\\xe9.txt", r.stderr)

    def fake_git(self, body):
        """Run check-staged.py with a `git` on PATH that runs `body` (Python)."""
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir(exist_ok=True)
        fake = bin_dir / "git"
        fake.write_text(f"#!{sys.executable}\nimport sys\nargs = sys.argv[1:]\n{body}\n")
        fake.chmod(0o755)
        env = {**GIT_ENV, "PATH": f"{bin_dir}{os.pathsep}{GIT_ENV['PATH']}"}
        return subprocess.run([sys.executable, str(SCRIPTS / "check-staged.py"), self.repo],
                              capture_output=True, text=True, env=env, check=False)

    def test_git_output_that_is_not_utf8_is_read(self):
        # Runs where the file system refuses such a name (the test above skips).
        r = self.fake_git(f"print({str(self.repo)!r}) if 'rev-parse' in args else "
                          "sys.stdout.buffer.write(b'caf\\xe9.txt\\0')")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("caf\\xe9.txt", r.stdout)

    def test_a_crash_is_exit_2(self):
        r = self.fake_git("sys.stdout.write('a\\0b')")  # a NUL in the top level crashes Path
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("not a pass", r.stderr)


class CheckFreshTest(GitRepoCase):
    """check-fresh.py: reports stamped with the tree they checked."""

    REPORTS = ("SPEC_EVAL.md", "lint/TEST.md", "CODE_REVIEW.md", "SECURITY_REVIEW.md")

    def setUp(self):
        super().setUp()
        self.assertEqual(run("exclude-artifacts.py", self.repo).returncode, 0)
        self.artifacts = self.repo / ".auto-dev"
        self.write("src/app.py", "def add(a, b):\n    return b + a\n")

    def tree(self, *extra):
        r = run("check-fresh.py", "--print-tree", self.repo, *extra)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def stamp(self, tree=None, reports=REPORTS):
        tree = tree or self.tree()
        for name in reports:
            path = self.artifacts / name
            path.parent.mkdir(parents=True, exist_ok=True)
            # lint reports carry it as a list item, the others as a plain line.
            line = f"- **Tree:** `{tree}`" if name.startswith("lint/") else f"Tree: {tree}"
            path.write_text(f"# {name}\n\n{line}\n")
        return tree

    def check(self, *extra):
        return run("check-fresh.py", self.repo, self.artifacts, *extra)

    def test_fresh(self):
        self.stamp()
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("FRESH: 4 report(s)", r.stdout)

    def test_print_tree_leaves_the_index_alone(self):
        self.write("src/new.py", "x = 1\n")
        before = self.git("status", "--porcelain")
        self.tree()
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertIn("?? src/new.py", before)

    def test_a_file_the_running_app_left_is_not_in_the_tree_hash(self):
        tree = self.stamp()
        # `app down` recorded dev.db: its appearing, and its deletion, leave
        # every result fresh; the committed change.ts still counts.
        self.write("data/dev.db", "rows\n")
        (self.artifacts / "app-appeared.json").write_text(json.dumps(
            {"files": [{"path": "data/dev.db", "session": "s1"}]}))
        self.assertEqual(self.tree(), tree)
        self.assertEqual(self.check().returncode, 0)
        (self.repo / "data" / "dev.db").unlink()
        self.assertEqual(self.tree(), tree)
        # Once it is at HEAD it is part of the code, as any file is.
        self.write("data/dev.db", "rows\n")
        self.git("add", "data/dev.db")
        self.git("commit", "-q", "-m", "keep the db")
        self.assertNotEqual(self.tree(), tree)
        self.git("rm", "-q", "--cached", "data/dev.db")
        self.git("commit", "-q", "-m", "drop it again")
        # A record that can't be read leaves nothing out: never a false fresh.
        (self.artifacts / "app-appeared.json").write_text("{not json")
        self.assertNotEqual(self.tree(), tree)

    def test_a_forged_record_never_leaves_code_out_of_the_tree_hash(self):
        tree = self.stamp()
        self.write("src/other.py", "x = 1\n")
        with_other = self.tree()
        self.assertNotEqual(with_other, tree)
        record = self.artifacts / "app-appeared.json"
        # A folder, the whole tree, a path outside it, an absolute path, a
        # tracked file: none is an untracked file git lists, so none is left
        # out, and check-fresh still runs.
        for forged in (".", "src", "src/", "../x", str(self.repo / "src" / "other.py"),
                       "src/app.py", "src/./other.py", ".auto-dev/PLAN.md"):
            record.write_text(json.dumps({"files": [{"path": forged}]}))
            r = run("check-fresh.py", "--print-tree", self.repo)
            self.assertEqual(r.returncode, 0, forged + r.stderr)
            self.assertEqual(r.stdout.strip(), with_other, forged)
        # The untracked file itself, named plainly, is left out.
        record.write_text(json.dumps({"files": [{"path": "src/other.py"}]}))
        self.assertEqual(self.tree(), tree)

    def test_print_tree_works_when_the_repo_ignores_auto_dev(self):
        # git 2.50 refuses an exclude pathspec that names an ignored path.
        self.write(".gitignore", ".auto-dev/\n")
        self.git("add", ".gitignore")
        self.git("commit", "-q", "-m", "ignore .auto-dev/")
        (self.artifacts / "PLAN.md").write_text("spec\n")
        tree = self.tree()
        listing = self.git("ls-tree", "-r", "--name-only", tree)
        self.assertNotIn(".auto-dev", listing)
        self.assertIn("src/app.py", listing)

    def test_edited_file_is_stale(self):
        self.stamp()
        self.write("src/app.py", "def add(a, b):\n    return a - b\n")
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("STALE: SPEC_EVAL.md", r.stderr)
        self.assertIn("src/app.py", r.stderr)  # what changed since the check

    def test_same_size_edit_right_after_commit_is_seen(self):
        # git trusts a file's cached stat unless the index's own mtime says it
        # may be stale ("racy git"); a copied index must keep that mtime.
        for i in range(30):
            self.write("src/app.py", f"x = {i % 10}a\n")
            self.git("add", "src/app.py")
            self.git("commit", "-q", "-m", f"c{i}")
            self.write("src/app.py", f"x = {i % 10}b\n")
            self.assertNotEqual(self.tree(), self.git("rev-parse", "HEAD^{tree}").strip(),
                                f"try {i}: a same-size edit was missed")

    def test_new_untracked_file_is_stale(self):
        self.stamp()
        self.write("src/extra.py", "y = 2\n")
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("src/extra.py", r.stderr)

    def test_missing_report_or_stamp_is_stale(self):
        self.stamp(reports=self.REPORTS[:3])
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISSING: SECURITY_REVIEW.md", r.stderr)
        (self.artifacts / "SECURITY_REVIEW.md").write_text("# Security review\n")
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("NO STAMP: SECURITY_REVIEW.md", r.stderr)

    def test_deleted_file_is_stale_and_ignored_file_is_not(self):
        self.write(".gitignore", "build/\n")
        self.git("add", ".gitignore")
        self.git("commit", "-q", "-m", "ignore build/")
        self.stamp()
        self.write("build/out.txt", "generated\n")
        self.assertEqual(self.check().returncode, 0)
        (self.repo / "tests/test_app.py").unlink()
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("tests/test_app.py", r.stderr)

    def test_stamp_that_is_not_a_hash_is_no_stamp(self):
        self.stamp()
        (self.artifacts / "SPEC_EVAL.md").write_text("# x\n\nTree: changed during the run\n")
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("NO STAMP: SPEC_EVAL.md", r.stderr)

    def test_unknown_old_tree_says_so(self):
        self.stamp(tree="0" * 40)
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("changed since: unknown", r.stderr)

    def test_artifacts_in_the_real_index_are_left_out(self):
        tree = self.stamp()
        self.git("add", "-f", ".auto-dev/SPEC_EVAL.md")
        self.assertEqual(self.tree(), tree)

    def test_non_utf8_file_name_does_not_crash(self):
        if sys.platform in ("darwin", "win32"):
            self.skipTest("the file system needs valid UTF-8 names")
        self.stamp()
        (self.repo / os.fsdecode(b"bad\xff.txt")).write_text("x\n")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("bad", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_phase_5_checks_only_its_own_reports(self):
        self.stamp(reports=self.REPORTS[:2])
        self.assertEqual(self.check().returncode, 1)
        r = self.check("--phase", "5")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_phase_5_needs_a_lint_report(self):
        self.stamp(reports=self.REPORTS[:1])
        r = self.check("--phase", "5")
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISSING: lint/", r.stderr)

    def test_changes_under_auto_dev_are_ignored(self):
        self.stamp()
        (self.artifacts / "WORK_LOG.md").write_text("# Work Log\n")
        # Even if its self-exclusion were lost, .auto-dev/ is not part of the code.
        (self.artifacts / ".gitignore").unlink()
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_ref_head_matches_after_commit(self):
        tree = self.stamp()
        self.git("add", "src/app.py")
        self.git("commit", "-q", "-m", "change")
        self.assertEqual(self.tree("--ref", "HEAD"), tree)
        r = self.check("--ref", "HEAD")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_ref_sees_a_commit_the_check_never_saw(self):
        self.stamp()
        self.git("add", "src/app.py")
        self.git("commit", "-q", "-m", "change")
        self.write("src/app.py", "def add(a, b):\n    return 0\n")
        self.git("commit", "-q", "-am", "someone else's push")
        r = self.check("--ref", "HEAD")
        self.assertEqual(r.returncode, 1)
        self.assertIn("src/app.py", r.stderr)

    def test_unknown_ref_cannot_run(self):
        self.stamp()
        r = self.check("--ref", "no-such-branch")
        self.assertEqual(r.returncode, 2)
        self.assertIn("ERROR", r.stderr)

    def test_not_a_git_tree(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        for args in (("--print-tree", plain), (plain, self.artifacts)):
            r = run("check-fresh.py", *args)
            self.assertEqual(r.returncode, 2)
            self.assertIn("ERROR", r.stderr)

    def test_needs_an_artifact_dir_or_print_tree(self):
        for args in ((self.repo,), ("--print-tree", self.repo, self.artifacts)):
            r = run("check-fresh.py", *args)
            self.assertEqual(r.returncode, 2)
            self.assertIn("ERROR", r.stderr)


class CheckTestsTest(GitRepoCase):
    def audit(self, *extra):
        return run("check-tests.py", self.repo, "--base", "HEAD", *extra)

    def test_clean_change(self):
        self.write("src/app.py", "def add(a, b):\n    return b + a\n")
        r = self.audit()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_deleted_test(self):
        (self.repo / "tests/test_app.py").unlink()
        r = self.audit()
        self.assertEqual(r.returncode, 1)
        self.assertIn("DELETED_TEST", r.stdout)

    def test_removed_assertion(self):
        self.write("tests/test_app.py",
                   "from src.app import add\n\n\ndef test_add():\n    add(1, 2)\n")
        r = self.audit()
        self.assertEqual(r.returncode, 1)
        self.assertIn("REMOVED_ASSERTION", r.stdout)

    def test_added_skip(self):
        self.write("tests/test_app.py",
                   "import pytest\nfrom src.app import add\n\n\n@pytest.mark.skip\n"
                   "def test_add():\n    assert add(1, 2) == 3\n")
        r = self.audit()
        self.assertEqual(r.returncode, 1)
        self.assertIn("ADDED_SKIP", r.stdout)

    def test_new_test_without_assertions(self):
        self.write("tests/test_new.py", "def test_nothing():\n    pass\n")
        r = self.audit()
        self.assertEqual(r.returncode, 1)
        self.assertIn("NO_ASSERTIONS", r.stdout)

    # The acceptance checks are committed as their own commit before the
    # build; check-tests guards every line a tests commit added.
    def make_tests_commit(self, files):
        for rel, text in files.items():
            self.write(rel, text)
        self.git("add", *files)
        self.git("commit", "-q", "-m", "test: acceptance checks")
        return self.git("rev-parse", "HEAD").strip()

    def guarded(self, *shas, base=None):
        args = [a for sha in shas for a in ("--tests-commit", sha)]
        return run("check-tests.py", self.repo, "--base", base or self.cut, *args)

    def committed_check(self):
        self.cut = self.git("rev-parse", "HEAD").strip()
        return self.make_tests_commit(
            {"tests/test_accept.py": "def test_accept():\n    assert add(1, 2) == 3\n"})

    def test_a_committed_check_left_alone_is_clean(self):
        sha = self.committed_check()
        self.write("src/app.py", "def add(a, b):\n    return b + a\n")
        r = self.guarded(sha)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_changed_line_of_a_committed_check_is_modified(self):
        sha = self.committed_check()
        self.write("tests/test_accept.py", "def test_accept():\n    assert True\n")
        r = self.guarded(sha)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("ACCEPTANCE_MODIFIED\ttests/test_accept.py:2", r.stdout)

    def test_a_deleted_check_file_is_missing(self):
        sha = self.committed_check()
        (self.repo / "tests/test_accept.py").unlink()
        r = self.guarded(sha)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("ACCEPTANCE_MISSING\ttests/test_accept.py", r.stdout)

    def test_lines_added_around_the_checks_are_fine(self):
        # The check added a test to tests/test_app.py; the coder adds another
        # above and below it.
        self.cut = self.git("rev-parse", "HEAD").strip()
        base = (self.repo / "tests/test_app.py").read_text()
        added = "\n\ndef test_add_negative():\n    assert add(-1, -2) == -3\n"
        sha = self.make_tests_commit({"tests/test_app.py": base + added})
        coder = "\n\ndef test_add_zero():\n    assert add(0, 0) == 0\n"
        self.write("tests/test_app.py", base + coder + added + coder.replace("zero", "two"))
        r = self.guarded(sha)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.write("tests/test_app.py", base + added.replace("-3", "-4") + coder)
        r = self.guarded(sha)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("ACCEPTANCE_MODIFIED\ttests/test_app.py:", r.stdout)
        # A line the repo had before is not the checks': changing it is the
        # ordinary audit's business, not a tampered check.
        self.write("tests/test_app.py", base.replace("== 3", "== 3  # sum") + added)
        self.assertNotEqual(self.guarded(sha).returncode, 3)

    def test_a_later_tests_commit_is_guarded_and_a_repair_is_judged_against_itself(self):
        first = self.committed_check()
        repair = self.make_tests_commit(
            {"tests/test_accept.py": "def test_accept():\n    assert add(1, 2) == 3\n"
                                     "\n\ndef test_accept_more():\n    assert add(2, 2) == 4\n"})
        self.assertEqual(self.guarded(first, repair).returncode, 0)
        self.write("tests/test_accept.py", "def test_accept():\n    assert add(1, 2) == 3\n"
                   "\n\ndef test_accept_more():\n    assert add(2, 2) == 5\n")
        r = self.guarded(first, repair)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("ACCEPTANCE_MODIFIED\ttests/test_accept.py:6", r.stdout)
        # A repair that changed a line: the repaired line is the one guarded.
        fixed = self.make_tests_commit(
            {"tests/test_accept.py": "def test_accept():\n    assert add(1, 2) == 3\n"
                                     "\n\ndef test_accept_more():\n    assert add(2, 3) == 5\n"})
        self.assertEqual(self.guarded(first, repair, fixed).returncode, 0)

    def test_appending_after_a_last_line_with_no_newline_is_fine(self):
        self.cut = self.git("rev-parse", "HEAD").strip()
        sha = self.make_tests_commit({"tests/test_accept.py":
                                      "def test_accept():\n    assert add(1, 2) == 3"})
        self.write("tests/test_accept.py", "def test_accept():\n    assert add(1, 2) == 3\n"
                   "\n\ndef test_mine():\n    assert add(0, 0) == 0\n")
        r = self.guarded(sha)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_blame_ignore_list_in_the_config_does_not_hide_a_line(self):
        # A tests commit that changed a line the repo had: a configured ignore
        # list naming it would hand the line back to the old commit.
        self.cut = self.git("rev-parse", "HEAD").strip()
        old = (self.repo / "tests/test_app.py").read_text()
        sha = self.make_tests_commit(
            {"tests/test_app.py": old.replace("== 3", "== 3  # checked")})
        (self.repo / ".git-blame-ignore").write_text(sha + "\n")
        self.git("config", "blame.ignoreRevsFile", ".git-blame-ignore")
        self.write("tests/test_app.py", old)
        r = self.guarded(sha)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)

    def test_a_sha256_repo_is_guarded(self):
        repo = self.tmp / "sha256"
        made = subprocess.run(["git", "init", "-q", "--object-format=sha256", str(repo)],
                              capture_output=True, env=GIT_ENV, check=False)
        if made.returncode != 0:
            self.skipTest("this git can't create a SHA-256 repository")
        self.repo = repo
        self.write("src/app.py", "x = 1\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        sha = self.committed_check()
        self.assertEqual(len(sha), 64)
        self.write("tests/test_accept.py", "def test_accept():\n    assert True\n")
        r = self.guarded(sha)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("ACCEPTANCE_MODIFIED\ttests/test_accept.py:2", r.stdout)

    def test_a_new_file_the_coder_edits_later_is_audited_again(self):
        # Untouched, a tests commit's new file is left out of the rest of the
        # audit; once the coder edits it, it is audited like any test file.
        sha = self.committed_check()
        self.assertEqual(self.guarded(sha).returncode, 0)
        self.write("tests/test_accept.py", "import pytest\n\n\ndef test_accept():\n"
                   "    assert add(1, 2) == 3\n\n\n@pytest.mark.skip\ndef test_x():\n"
                   "    assert 1\n")
        r = self.guarded(sha)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)  # lines added around it
        self.assertIn("ADDED_SKIP\ttests/test_accept.py:8", r.stdout)

    def test_an_unknown_tests_commit_cannot_run(self):
        self.cut = self.git("rev-parse", "HEAD").strip()
        r = self.guarded("0" * 40)
        self.assertEqual(r.returncode, 2)
        self.assertIn("ERROR", r.stderr)


class MutateTest(GitRepoCase):
    CMD = f"{sys.executable} -c \"from src.app import add; assert add(1, 2) == 3\""

    def mutate(self, mutants, *extra):
        path = self.tmp / "mutants.json"
        path.write_text(json.dumps(mutants))
        return run("mutate.py", self.repo, "--mutants", path, *extra), path

    def test_caught_and_survived_mutants_restore_the_file(self):
        before = (self.repo / "src/app.py").read_bytes()
        r, path = self.mutate([
            {"id": "M1", "file": "src/app.py", "line": 2, "find": "a + b", "replace": "a - b",
             "condition": "1"},
            {"id": "M2", "file": "src/app.py", "line": 2, "find": "a + b", "replace": "b + a",
             "condition": "1"},
        ], "--cmd", self.CMD, "--timeout", "60")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)  # M2 survives
        self.assertEqual((self.repo / "src/app.py").read_bytes(), before)
        results = json.loads(Path(str(path) + ".results.json").read_text())
        self.assertEqual({m["id"]: m["status"] for m in results},
                         {"M1": "killed", "M2": "survived"})

    def test_restored_file_is_not_shadowed_by_cached_bytecode(self):
        # The restored file must get a newer mtime than the mutant, or Python
        # (like any mtime-based build cache) keeps running the mutant's bytecode.
        r, _ = self.mutate([{"id": "M1", "file": "src/app.py", "line": 2, "find": "a + b",
                             "replace": "a - b"}], "--cmd", self.CMD, "--timeout", "60")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        after = subprocess.run(self.CMD, shell=True, cwd=self.repo, capture_output=True,
                               text=True, check=False)
        self.assertEqual(after.returncode, 0, after.stderr)

    def test_red_baseline_mutates_nothing(self):
        before = (self.repo / "src/app.py").read_bytes()
        r, _ = self.mutate([{"id": "M1", "file": "src/app.py", "line": 2, "find": "a + b",
                             "replace": "a - b"}], "--cmd", "exit 1", "--timeout", "60")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual((self.repo / "src/app.py").read_bytes(), before)

    def test_malformed_mutants_file(self):
        r, _ = self.mutate({"not": "a list"}, "--cmd", self.CMD)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_exit_file_holds_the_exit_code_whatever_ends_the_run(self):
        # A caller running it in the background needs no `echo $?`, which a
        # permission check refuses as a shell variable.
        exit_file = self.tmp / "mutate.exit"
        r, _ = self.mutate([{"id": "M1", "file": "src/app.py", "line": 2, "find": "a + b",
                             "replace": "b + a"}], "--cmd", self.CMD, "--timeout", "60",
                           "--exit-file", exit_file)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)  # it survives
        self.assertEqual(exit_file.read_text(), "1\n")
        r, _ = self.mutate([], "--timeout", "nope", "--exit-file", exit_file)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)  # a usage error
        self.assertEqual(exit_file.read_text(), "2\n")

    def start_run_held_on_a_mutant(self, name):
        """Start mutate.py on one mutant of src/app.py with a test command that
        passes at once on the original but hangs while the mutant is in place;
        return once the mutant is in the tree and its test run has started."""
        probe = self.tmp / "hang_on_mutant.py"
        probe.write_text(
            "import os\nimport sys\nimport time\nfrom pathlib import Path\n\n"
            "if 'a - b' in Path('src/app.py').read_text():\n"
            "    marker = Path(sys.argv[1])\n"
            "    part = marker.with_name(marker.name + '.part')\n"
            "    part.write_text(str(os.getpid()))\n"
            "    os.replace(part, marker)\n"
            "    time.sleep(120)\n")
        mutants = self.tmp / f"mutants-{name}.json"
        mutants.write_text(json.dumps([{"id": "M1", "file": "src/app.py", "line": 2,
                                        "find": "a + b", "replace": "a - b",
                                        "condition": "1"}]))
        marker = self.tmp / f"hanging-{name}.pid"
        exit_file = self.tmp / f"mutate-{name}.exit"
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS / "mutate.py"), str(self.repo), "--mutants",
             str(mutants), "--cmd", f'"{sys.executable}" "{probe}" "{marker}"',
             "--timeout", "300", "--exit-file", str(exit_file)],
            env=GIT_ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop_held_run, proc, marker)
        deadline = time.monotonic() + 60
        while not marker.exists():
            if proc.poll() is not None:
                self.fail(f"mutate.py ended (exit {proc.returncode}) before the mutant ran")
            if time.monotonic() > deadline:
                self.fail("the mutant's test run never started")
            time.sleep(0.05)
        return proc, mutants, exit_file

    def stop_held_run(self, proc, marker):
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        try:
            os.kill(int(marker.read_text()), signal.SIGKILL)
        except (OSError, ValueError):
            pass

    def test_a_run_stopped_by_a_signal_mid_mutant_restores_the_file_and_writes_6(self):
        original = (self.repo / "src/app.py").read_bytes()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(signal=sig.name):
                (self.repo / "src/app.py").write_bytes(original)
                proc, _, exit_file = self.start_run_held_on_a_mutant(sig.name)
                self.assertIn(b"a - b", (self.repo / "src/app.py").read_bytes())
                proc.send_signal(sig)
                self.assertEqual(proc.wait(timeout=60), 6)
                self.assertEqual((self.repo / "src/app.py").read_bytes(), original)
                self.assertEqual(exit_file.read_text().strip(), "6")
                self.assertEqual(self.git("status", "--porcelain"), "")

    def test_a_run_killed_hard_mid_mutant_is_put_back_by_restore_once_it_is_dead(self):
        original = (self.repo / "src/app.py").read_bytes()
        proc, mutants, _ = self.start_run_held_on_a_mutant("SIGKILL")
        alive = run("mutate.py", self.repo, "--restore", "--mutants", mutants)
        self.assertEqual(alive.returncode, 9, alive.stdout + alive.stderr)  # still running
        self.assertIn(b"a - b", (self.repo / "src/app.py").read_bytes())
        proc.kill()
        proc.wait(timeout=60)
        self.assertIn(b"a - b", (self.repo / "src/app.py").read_bytes())  # left behind
        r = run("mutate.py", self.repo, "--restore", "--mutants", mutants)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.repo / "src/app.py").read_bytes(), original)
        self.assertEqual(self.git("status", "--porcelain"), "")

    # A probe test command: on the unmutated file it passes at once; with the
    # mutant `a - b` in place it writes its pid to the marker (via a rename, so
    # the marker is never read half-written) and hangs, holding the run
    # mid-mutant until the test stops it.
    PROBE = (
        "import os, sys, time\n"
        "if 'a - b' in open('src/app.py').read():\n"
        "    tmp = sys.argv[1] + '.tmp'\n"
        "    with open(tmp, 'w') as f:\n"
        "        f.write(str(os.getpid()))\n"
        "    os.replace(tmp, sys.argv[1])\n"
        "    time.sleep(120)\n"
    )

    def start_hanging_mutant(self, name):
        """Start mutate.py on one mutant whose test run hangs; return once the
        mutant is in place and its test is running. Each caller's files are
        named after `name`, so what one round leaves cannot touch another."""
        probe = self.tmp / "probe.py"
        probe.write_text(self.PROBE)
        path = self.tmp / f"mutants-{name}.json"
        path.write_text(json.dumps([{"id": "M1", "file": "src/app.py", "line": 2,
                                     "find": "a + b", "replace": "a - b"}]))
        marker = self.tmp / f"probe-{name}.pid"
        exit_file = self.tmp / f"mutate-{name}.exit"
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS / "mutate.py"), str(self.repo), "--mutants", str(path),
             "--cmd", f'"{sys.executable}" "{probe}" "{marker}"', "--timeout", "300",
             "--exit-file", str(exit_file)],
            env=GIT_ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.kill_if_alive, proc)
        self.addCleanup(self.kill_probe, marker)
        deadline = time.monotonic() + 60
        while not marker.exists():
            if proc.poll() is not None:
                self.fail(f"mutate.py ended ({proc.returncode}) before the mutant's test ran")
            if time.monotonic() > deadline:
                self.fail("the mutant's test run never started")
            time.sleep(0.05)
        return proc, path, marker, exit_file

    @staticmethod
    def kill_if_alive(proc):
        if proc.poll() is None:
            proc.kill()
            proc.wait()

    @staticmethod
    def kill_probe(marker):
        try:
            os.kill(int(marker.read_text()), signal.SIGKILL)
        except (OSError, ValueError):  # already gone, or no marker
            pass

    def test_a_signal_during_a_mutant_s_test_run_restores_the_file_and_writes_6(self):
        # A tool that times out a blocking call signals it; the tree must come
        # back clean, with 6 in the exit file.
        src = self.repo / "src/app.py"
        before = src.read_bytes()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(signal=sig.name):
                src.write_bytes(before)
                proc, path, _, exit_file = self.start_hanging_mutant(sig.name)
                proc.send_signal(sig)
                self.assertEqual(proc.wait(timeout=60), 6)
                self.assertEqual(exit_file.read_text(), "6\n")
                self.assertEqual(src.read_bytes(), before)
                self.assertFalse(Path(str(path) + ".backup").exists())
                self.assertFalse(Path(str(path) + ".lock").exists())
                self.assertEqual(self.git("status", "--porcelain"), "")

    def test_a_hard_kill_mid_mutant_leaves_backups_that_restore_puts_back(self):
        src = self.repo / "src/app.py"
        before = src.read_bytes()
        proc, path, marker, exit_file = self.start_hanging_mutant("SIGKILL")
        proc.kill()
        proc.wait()  # reaped, so the pid in the lock reads as dead
        self.kill_probe(marker)  # in its own session, it outlives its parent
        self.assertIn("a - b", src.read_text())
        self.assertTrue(Path(str(path) + ".backup").is_dir())
        self.assertTrue(Path(str(path) + ".lock").exists())
        self.assertFalse(exit_file.exists())
        r = run("mutate.py", self.repo, "--mutants", path, "--cmd", self.CMD)
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        r = run("mutate.py", self.repo, "--restore", "--mutants", path)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("RESTORED", r.stdout)
        self.assertEqual(src.read_bytes(), before)
        self.assertFalse(Path(str(path) + ".backup").exists())
        self.assertFalse(Path(str(path) + ".lock").exists())


@unittest.skipUnless(importlib.util.find_spec("yaml"), "PyYAML is not installed")
class ValidateConfigTest(unittest.TestCase):
    def validate(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".auto-dev.yml"
            path.write_text(text)
            return run("validate-config.py", path)

    def test_valid(self):
        r = self.validate("iteration_budget: 3\nmutation:\n  max: 10\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("VALID", r.stdout)

    def test_typo_is_named(self):
        r = self.validate("iteration_budgt: 3\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("iteration_budget", r.stderr)

    def test_the_removed_staging_key_is_refused(self):
        r = self.validate("branches:\n  base: main\n  staging: staging\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("branches.staging: removed in 4.0", r.stderr)
        self.assertNotIn("unknown key", r.stderr)
        self.assertEqual(self.validate("branches:\n  base: main\n").returncode, 0)

    def test_checkpoint_events(self):
        self.assertEqual(self.validate("checkpoint_events: 40\n").returncode, 0)
        for bad in ("0", "x"):
            r = self.validate(f"checkpoint_events: {bad}\n")
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn("checkpoint_events", r.stderr)

    def test_continue_workers(self):
        for good in ("true", "false"):
            self.assertEqual(self.validate(f"continue_workers: {good}\n").returncode, 0)
        r = self.validate("continue_workers: sometimes\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("continue_workers", r.stderr)
        r = self.validate("continue_worker: false\n")  # a typo is named
        self.assertEqual(r.returncode, 1)
        self.assertIn("continue_workers", r.stderr + r.stdout)
        # Repo policy, like the budget: not a key a saved profile holds.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.yml"
            path.write_text("setup: []\ngate: []\ncontinue_workers: false\n")
            r = run("validate-config.py", "--profile", path)
        self.assertEqual(r.returncode, 1)
        self.assertIn("continue_workers", r.stderr)

    def test_mutation_max_out_of_range(self):
        r = self.validate("mutation:\n  max: 500\n")
        self.assertEqual(r.returncode, 1)

    def test_mutation_standard_max(self):
        for good in ("0", "3", "50"):
            r = self.validate(f"mutation:\n  max: 20\n  standard_max: {good}\n")
            self.assertEqual(r.returncode, 0, good + r.stderr)
        for bad in ("51", "-1", "few"):
            r = self.validate(f"mutation:\n  standard_max: {bad}\n")
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn("mutation.standard_max", r.stderr)
        r = self.validate("mutation:\n  standard: 3\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("standard_max", r.stderr)

    def test_publish_app_output_is_true_or_false_in_a_profile_or_the_override(self):
        for value in ("true", "false"):
            r = self.validate(f"publish_app_output: {value}\n")
            self.assertEqual(r.returncode, 0, r.stderr)
            r = self.validate_profile(self.PROFILE + f"publish_app_output: {value}\n")
            self.assertEqual(r.returncode, 0, r.stderr)  # a profile key too
        for bad in ("0", '"no"', "[]"):
            r = self.validate(f"publish_app_output: {bad}\n")
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn("publish_app_output: expected true or false", r.stderr)

    def test_old_code_runs_is_true_or_false_in_a_profile_or_the_override(self):
        for value in ("true", "false"):
            r = self.validate(f"old_code_runs: {value}\n")
            self.assertEqual(r.returncode, 0, r.stderr)
            r = self.validate_profile(self.PROFILE + f"old_code_runs: {value}\n")
            self.assertEqual(r.returncode, 0, r.stderr)  # a profile key too
        for bad in ("0", '"off"', "[]"):
            r = self.validate(f"old_code_runs: {bad}\n")
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn("old_code_runs: expected true or false", r.stderr)

    def test_symbol_lookup_valid(self):
        r = self.validate('symbol_lookup:\n  definition: "dexter lookup <symbol>"\n'
                          '  references: "dexter references <symbol>"\n')
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_symbol_lookup_needs_placeholder(self):
        r = self.validate('symbol_lookup:\n  definition: "dexter lookup"\n')
        self.assertEqual(r.returncode, 1)
        self.assertIn("<symbol>", r.stderr)

    def test_gate_files_form_needs_its_placeholder(self):
        ok = ('gate:\n  - { kind: test, command: "npm test", report: "TEST.md",'
              ' files: "npx vitest run <files>" }\n')
        r = self.validate(ok)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.validate(ok.replace(" <files>", ""))
        self.assertEqual(r.returncode, 1)
        self.assertIn("gate[0].files", r.stderr)
        self.assertIn("<files>", r.stderr)

    def test_symbol_lookup_unknown_field(self):
        r = self.validate('symbol_lookup:\n  lookup: "dexter lookup <symbol>"\n')
        self.assertEqual(r.returncode, 1)
        self.assertIn("symbol_lookup", r.stderr)

    def test_property_testing_names_a_library_on_one_line(self):
        r = self.validate('property_testing: "prop-lib"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("property_testing", r.stdout)
        r = self.validate_profile(self.PROFILE + 'property_testing: "prop-lib"\n')
        self.assertEqual(r.returncode, 0, r.stderr)  # a profile key, not repo policy
        for off in ("none", "None"):  # how .auto-dev.yml turns a profile's off
            self.assertEqual(self.validate(f"property_testing: {off}\n").returncode, 0, off)
        for bad in ('""', '"  "', '"prop-lib\\nand another"', "[prop-lib]", "true",
                    '"`prop-lib`"'):
            r = self.validate(f"property_testing: {bad}\n")
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn("property_testing", r.stderr)

    PR_KEYS = ('commit_format: "<type>(<scope>): <summary>, e.g. feat(todos): add due '
               'dates"\n'
               'pr_title_format: "Same as the commit subject"\n'
               'pr_body:\n  template: ".github/PULL_REQUEST_TEMPLATE/feature.md"\n'
               '  evidence_heading: "How was this tested?"\n'
               '  sections: ["What", "Why"]\n'
               'pr_guidance: ["CONTRIBUTING.md", "~/.claude/skills/pr/SKILL.md"]\n')

    def test_the_pr_conventions_are_profile_keys_the_repo_may_set_too(self):
        r = self.validate(self.PR_KEYS.replace(', "~/.claude/skills/pr/SKILL.md"', ""))
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.validate_profile(self.PROFILE + self.PR_KEYS)
        self.assertEqual(r.returncode, 0, r.stderr)
        for key in ("commit_format", "pr_title_format", "pr_body", "pr_guidance"):
            self.assertIn(key, r.stdout)

    def test_a_title_check_left_in_a_file_is_no_longer_used_but_no_error(self):
        line = 'pr_title_check: "node scripts/check-title.js <title>"\n'
        for r in (self.validate(line), self.validate_profile(self.PROFILE + line)):
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("pr_title_check: no longer used", r.stdout)

    def test_the_repo_s_file_may_name_only_its_own_guidance(self):
        # A committed .auto-dev.yml must not point the run at your own files.
        for bad in ("~/.ssh/id_rsa", "/etc/hosts", "../../etc/hosts", "docs/../../x.md",
                    "C:/x.md"):
            r = self.validate(f'pr_guidance: ["{bad}"]\n')
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn("not a path inside the repo", r.stderr)
            r = self.validate_profile(self.PROFILE + f'pr_guidance: ["{bad}"]\n')
            self.assertEqual(r.returncode, 0, r.stderr)  # a profile you confirmed may
        r = self.validate('pr_guidance: ["CONTRIBUTING.md", "docs/./pr.md"]\n')
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_pr_conventions_are_checked(self):
        for bad, said in (('commit_format: ""\n', "commit_format: must be one non-empty"),
                          ('pr_title_format: "a\\nb"\n', "pr_title_format: must be one"),
                          ("commit_format: [a]\n", "commit_format: expected a string"),
                          ('pr_body:\n  heading: "Tests"\n', "did you mean `evidence_heading`"),
                          ('pr_body:\n  sections: "What"\n', "pr_body.sections: expected a list"),
                          ('pr_body:\n  sections: [1]\n', "pr_body.sections[0]"),
                          ('pr_body:\n  evidence_heading: ""\n', "pr_body.evidence_heading"),
                          ('pr_body:\n  evidence_heading: "## Summary"\n',
                           "is where the summary goes"),
                          ('pr_guidance: "CLAUDE.md"\n', "pr_guidance: expected a list")):
            r = self.validate(bad)
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn(said, r.stderr, bad)

    def test_held_back_checks_is_true_or_false(self):
        for value in ("true", "false"):
            r = self.validate(f"held_back_checks: {value}\n")
            self.assertEqual(r.returncode, 0, r.stderr)
            r = self.validate_profile(self.PROFILE + f"held_back_checks: {value}\n")
            self.assertEqual(r.returncode, 0, r.stderr)  # a profile key too
        for bad in ('"on"', "1", "[true]"):
            r = self.validate(f"held_back_checks: {bad}\n")
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn("held_back_checks", r.stderr)

    RECIPE = ('run_recipe:\n  seed: ["npm run build"]\n  start: "npm run dev"\n'
              '  ready: "node scripts/ready.js"\n  ready_timeout: 60\n'
              '  stop: "npm run dev:stop"\n  sign_in: ["node scripts/sign-in.js"]\n'
              '  exercise:\n    address: "http://localhost:3000"\n'
              '    request: "node scripts/request.js <args>"\n'
              '    cli: "node dist/cli.js <args>"\n    browser: "<browser-tool> <args>"\n')

    def test_run_recipe_says_how_to_start_use_and_stop_the_app(self):
        r = self.validate_profile(self.PROFILE + self.RECIPE)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("run_recipe", r.stdout)
        # Nothing to start: the built command line is the app.
        r = self.validate_profile(
            self.PROFILE + 'run_recipe:\n  exercise:\n    cli: "node dist/cli.js"\n')
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_auto_dev_yml_may_only_turn_the_run_recipe_off(self):
        for off in ("run_recipe: none\n", "run_recipe: None\n"):
            self.assertEqual(self.validate(off).returncode, 0, off)
        # A file in the repo never supplies a start command: nobody confirmed it.
        for block in (self.RECIPE, 'run_recipe:\n  exercise:\n    cli: "node x.js"\n'):
            r = self.validate(block)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("a repo's .auto-dev.yml may only turn the recipe off", r.stderr)
            self.assertIn("the profile the user confirms", r.stderr)

    def test_a_run_recipe_that_could_not_be_run_safely_is_invalid(self):
        for change, said in (
                (('  ready: "node scripts/ready.js"\n', ""), "`start` needs `ready`"),
                (('  start: "npm run dev"\n', ""), "run_recipe.ready: needs `start`"),
                (('"<browser-tool> <args>"', "\"<browser-tool> '<args>'\""),
                 "run_recipe.exercise.browser: write <args> unquoted"),
                (("ready_timeout: 60", "ready_timeout: 0"), "must be 1 to 900 seconds"),
                (("ready_timeout: 60", "ready_timeout: true"), "must be 1 to 900 seconds"),
                (('seed: ["npm run build"]', 'seed: "npm run build"'),
                 "run_recipe.seed: expected a list of commands"),
                (('stop: "npm run dev:stop"', 'stop: ""'), "run_recipe.stop: expected a "),
                (("    address:", "    adress:"), "run_recipe.exercise: unknown key `adress`"),
                # A form that is only its arguments would run any command.
                (('"node dist/cli.js <args>"', '"<args>"'),
                 "run_recipe.exercise.cli: must start with the command it runs"),
                (('"node dist/cli.js <args>"', '" <args> --json"'),
                 "run_recipe.exercise.cli: must start with the command it runs"),
                (("  stop:", "  halt:"), "run_recipe: unknown key `halt`")):
            r = self.validate_profile(self.PROFILE + self.RECIPE.replace(*change))
            self.assertEqual(r.returncode, 1, said + r.stdout)
            self.assertIn(said, r.stderr)
        for bad, said in (("run_recipe: true\n", "expected a mapping, or `none`"),
                          ('run_recipe:\n  start: "a"\n  ready: "b"\n',
                           "run_recipe.exercise: expected a mapping"),
                          ('run_recipe:\n  exercise:\n    address: "x"\n',
                           "names no way to use the app")):
            r = self.validate_profile(self.PROFILE + bad)
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn(said, r.stderr)

    def validate_profile(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "web-app.yml"
            path.write_text(text)
            return run("validate-config.py", "--profile", path)

    PROFILE = ('stack: typescript\nsetup: ["npm ci"]\ngate:\n'
               '  - { kind: test, command: "npm test", report: "TEST.md" }\n')

    def test_profile_valid(self):
        r = self.validate_profile(self.PROFILE + "ci: github-actions\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("is a profile with", r.stdout)

    def test_profile_needs_setup_and_gate(self):
        r = self.validate_profile("stack: typescript\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("must set `setup`", r.stderr)
        self.assertIn("must set `gate`", r.stderr)

    def test_profile_rejects_repo_policy_keys(self):
        r = self.validate_profile(self.PROFILE + "iteration_budget: 3\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn(".auto-dev.yml", r.stderr)

    def test_profile_gate_needs_a_test(self):
        r = self.validate_profile(
            'setup: []\ngate:\n'
            '  - { kind: lint, command: "npx eslint .", report: "LINT.md" }\n')
        self.assertEqual(r.returncode, 1)
        self.assertIn("kind: test", r.stderr)

    def test_missing_profile_is_invalid(self):
        r = run("validate-config.py", "--profile", "/nonexistent/web-app.yml")
        self.assertEqual(r.returncode, 1)

    def test_override_may_still_set_policy_keys(self):
        r = self.validate("stack: typescript\niteration_budget: 3\n")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_stack_alone_warns_it_selects_nothing(self):
        r = self.validate("stack: typescript\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no longer selects", r.stdout)
        r = self.validate(self.PROFILE)
        self.assertNotIn("no longer selects", r.stdout)

    SENSITIVE = 'sensitive_paths: ["src/middleware.ts", "src/users/**"]\n'

    def test_sensitive_paths_are_accepted_in_a_profile_and_an_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "web-app.yml"
            path.write_text(self.PROFILE + self.SENSITIVE)
            r = run("validate-config.py", "--profile", path)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(f"VALID: {path} is a profile with gate, sensitive_paths, "
                          "setup, stack.", r.stdout)
        r = self.validate(self.SENSITIVE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("VALID", r.stdout)

    def test_sensitive_paths_must_be_a_list_of_strings(self):
        r = self.validate('sensitive_paths: "src/middleware.ts"\n')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("ERROR    sensitive_paths: expected a list, got a string", r.stderr)
        r = self.validate("sensitive_paths: [3]\n")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("sensitive_paths[0]", r.stderr)

    def test_a_misspelled_sensitive_paths_key_suggests_the_right_one(self):
        r = self.validate('sensitive_path: ["src/middleware.ts"]\n')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("did you mean `sensitive_paths`", r.stderr)

    def profile_with_test_ids(self, tests=None, example=None):
        """A saved profile whose test check carries the given test-ID form and example."""
        extra = "".join(f', {key}: "{value}"' for key, value in
                        (("tests", tests), ("tests_example", example)) if value is not None)
        return ('stack: typescript\nsetup: ["npm ci"]\ngate:\n'
                '  - { kind: test, command: "npm test", report: "TEST.md", '
                f'files: "npx vitest run --reporter=verbose <files>"{extra} }}\n')

    def test_a_profile_may_give_a_test_id_form_with_a_list_or_one_id_and_an_example(self):
        r = self.validate_profile(self.profile_with_test_ids(
            "npx vitest run --reporter=verbose <tests>", "src/todos/delete.test.ts:14"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("VALID:", r.stdout)
        r = self.validate_profile(self.profile_with_test_ids("npx jest -t <test>"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("VALID:", r.stdout)

    def test_an_override_may_give_a_test_id_form_and_an_example(self):
        r = self.validate('gate:\n  - { kind: test, command: "npm test", report: "TEST.md",'
                          ' tests: "npx vitest run <tests>", tests_example: "src/a.test.ts:3" }\n')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("VALID:", r.stdout)

    def test_a_test_id_form_needs_exactly_one_placeholder_and_an_example_needs_the_form(self):
        r = self.validate_profile(self.profile_with_test_ids("npx vitest run"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        line = next((x for x in r.stderr.splitlines() if "gate[0].tests" in x), "")
        self.assertTrue(line.startswith("ERROR"), r.stderr)
        self.assertIn("<tests>", line)
        r = self.validate_profile(self.profile_with_test_ids("npx jest <tests> -t <test>"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("gate[0].tests", r.stderr)
        r = self.validate_profile(self.profile_with_test_ids(example="src/todos/delete.test.ts:14"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        line = next((x for x in r.stderr.splitlines() if "gate[0].tests_example" in x), "")
        self.assertTrue(line.startswith("ERROR"), r.stderr)

    def test_a_test_id_form_must_leave_its_placeholder_unquoted(self):
        # `run` quotes each ID itself: quotes in the form would reach the runner.
        for form in ('npx jest -t \\"<test>\\"', "npx jest -t '<test>'",
                     'npx vitest run \\"<tests>\\"', "npx jest -t=\\\\<test>"):
            r = self.validate_profile(self.profile_with_test_ids(form))
            self.assertEqual(r.returncode, 1, (form, r.stdout, r.stderr))
            line = next((x for x in r.stderr.splitlines() if "gate[0].tests" in x), "")
            self.assertTrue(line.startswith("ERROR"), (form, r.stderr))
            self.assertIn("unquoted", line, form)
        for form in ("npx playwright test --grep=<test>",
                     "sh -c 'cd web' && npx vitest run <tests>"):
            r = self.validate_profile(self.profile_with_test_ids(form))
            self.assertEqual(r.returncode, 0, (form, r.stdout, r.stderr))
            self.assertIn("VALID:", r.stdout)
        # Each form as written in the profile's double-quoted YAML string; the
        # comment shows the command it holds. All but the backtick one have no
        # mark right before the placeholder, so the span scan or the mark after
        # it refuses them.
        for form in ("npx jest -t '^<test>$'",          # npx jest -t '^<test>$'
                     'npx jest -t \\"^<test>$\\"',      # npx jest -t "^<test>$"
                     "`echo x <tests>`",                # `echo x <tests>`
                     "npx jest -t `<test>`",            # npx jest -t `<test>`
                     "npx vitest run <tests>'x'",       # npx vitest run <tests>'x'
                     "npx jest -t <test>\\\\ --verbose"):  # npx jest -t <test>\ --verbose
            r = self.validate_profile(self.profile_with_test_ids(form))
            self.assertEqual(r.returncode, 1, (form, r.stdout, r.stderr))
            line = next((x for x in r.stderr.splitlines() if "gate[0].tests" in x), "")
            self.assertTrue(line.startswith("ERROR"), (form, r.stderr))
            self.assertIn("unquoted", line, form)
        # An escaped quote inside an earlier span, or outside quotes, closes nothing.
        for form in ('npx vitest run -t \\"a\\\\\\"b\\" <tests>',  # -t "a\"b" <tests>
                     "npx vitest run it\\\\'s <tests>",         # it\'s <tests>
                     # A backslash inside '…' is literal, so the span closes.
                     "cd 'web\\\\' && npx jest -t <test>"):     # cd 'web\' && npx jest -t <test>
            r = self.validate_profile(self.profile_with_test_ids(form))
            self.assertEqual(r.returncode, 0, (form, r.stdout, r.stderr))
            self.assertIn("VALID:", r.stdout)
        # Every occurrence is checked, and a closed span or an escaped backslash
        # right before the placeholder is still a mark beside it.
        for form in ('npx jest <tests> && echo \\"<tests>\\"',  # npx jest <tests> && echo "<tests>"
                     'runner -t \\"x\\"<test>',                 # runner -t "x"<test>
                     "runner -t 'x'<test>",                     # runner -t 'x'<test>
                     "runner \\\\\\\\<test>"):                  # runner \\<test>
            r = self.validate_profile(self.profile_with_test_ids(form))
            self.assertEqual(r.returncode, 1, (form, r.stdout, r.stderr))
            line = next((x for x in r.stderr.splitlines() if "gate[0].tests" in x), "")
            self.assertTrue(line.startswith("ERROR"), (form, r.stderr))
            self.assertIn("unquoted", line, form)

    def test_a_form_may_not_hold_the_other_forms_placeholder(self):
        # `run` fills only its own placeholder; the shell would read one left in
        # as redirects (`<files> <path>`).
        for form in ("npx jest <files> <tests>", "npx jest <files> -t <test>"):
            r = self.validate_profile(self.profile_with_test_ids(form))
            self.assertEqual(r.returncode, 1, (form, r.stdout, r.stderr))
            line = next((x for x in r.stderr.splitlines() if "gate[0].tests" in x), "")
            self.assertTrue(line.startswith("ERROR"), (form, r.stderr))
            self.assertIn("<files>", line, form)
            r = self.validate('gate:\n  - { kind: test, command: "npm test", report: '
                              f'"TEST.md", tests: "{form}" }}\n')
            self.assertEqual(r.returncode, 1, (form, r.stdout, r.stderr))
            self.assertIn("gate[0].tests", r.stderr, form)
        for form in ("npx jest <files> <tests>", "npx jest <files> -t <test>"):
            r = self.validate('gate:\n  - { kind: test, command: "npm test", report: '
                              f'"TEST.md", files: "{form}" }}\n')
            self.assertEqual(r.returncode, 1, (form, r.stdout, r.stderr))
            line = next((x for x in r.stderr.splitlines() if "gate[0].files" in x), "")
            self.assertTrue(line.startswith("ERROR"), (form, r.stderr))
            self.assertIn("<test", line, form)

    def test_a_files_form_must_leave_its_placeholder_unquoted(self):
        # `run` quotes each path itself: inside the form's own quotes the shell
        # would expand a file named `$(…)`. Each form as written in the YAML
        # string; the comment shows the command it holds.
        def profile(form):
            return ('stack: typescript\nsetup: ["npm ci"]\ngate:\n'
                    '  - { kind: test, command: "npm test", report: "TEST.md", '
                    f'files: "{form}" }}\n')
        for form in ('npx jest \\"<files>\\"',        # npx jest "<files>"
                     "npx jest '<files>'",            # npx jest '<files>'
                     'npx eslint \\"./<files>\\"',    # npx eslint "./<files>"
                     "npx jest `<files>`"):           # npx jest `<files>`
            for r in (self.validate_profile(profile(form)),
                      self.validate('gate:\n  - { kind: test, command: "npm test", '
                                    f'report: "TEST.md", files: "{form}" }}\n')):
                self.assertEqual(r.returncode, 1, (form, r.stdout, r.stderr))
                line = next((x for x in r.stderr.splitlines() if "gate[0].files" in x), "")
                self.assertTrue(line.startswith("ERROR"), (form, r.stderr))
                self.assertIn("unquoted", line, form)
        # The schema's own forms, and a loop that takes the paths as words.
        for form in ("npx eslint <files>", "npx prettier --check <files>",
                     "npx vitest run --reporter=verbose <files>",
                     'npx tsc -p \\"web\\" <files>',  # npx tsc -p "web" <files>
                     # npx vitest run $(for f in <files>; do basename "$f"; done)
                     'npx vitest run $(for f in <files>; do basename \\"$f\\"; done)'):
            r = self.validate_profile(profile(form))
            self.assertEqual(r.returncode, 0, (form, r.stdout, r.stderr))
            self.assertIn("VALID:", r.stdout)

    def test_a_dollar_sign_right_before_a_placeholder_is_refused(self):
        # `$'…'` is bash's ANSI-C quoting, where `\'` doesn't close the
        # string: `npx jest $<files>` would let a path ending in a backslash
        # carry the next one out of its quotes.
        for key, form in (("files", "npx jest $<files>"), ("tests", "npx jest $<tests>"),
                          ("tests", "npx jest -t $<test>")):
            r = self.validate_profile(
                'stack: typescript\nsetup: ["npm ci"]\ngate:\n'
                '  - { kind: test, command: "npm test", report: "TEST.md", '
                f'{key}: "{form}" }}\n')
            self.assertEqual(r.returncode, 1, (form, r.stdout, r.stderr))
            line = next((x for x in r.stderr.splitlines() if f"gate[0].{key}" in x), "")
            self.assertTrue(line.startswith("ERROR"), (form, r.stderr))


    def test_an_args_placeholder_must_be_unquoted_in_the_command_and_each_form(self):
        # `run` quotes each argument after `--` itself: inside the profile's
        # own quotes, or after a `$`, the shell would expand an argument
        # `$(…)`. Each form as written in the YAML string; the comment shows
        # the command it holds.
        def profile(key, form):
            rest = {"command": "npm test", "files": "npx jest <files>",
                    "tests": "npx jest -t <test>"}
            rest[key] = form
            fields = ", ".join(f'{k}: "{v}"' for k, v in rest.items())
            return ('stack: typescript\nsetup: ["npm ci"]\ngate:\n'
                    f'  - {{ kind: test, report: "TEST.md", {fields} }}\n')
        for key, form in (("command", 'npm test -- \\"<args>\\"'),  # npm test -- "<args>"
                          ("command", "npm test -- '<args>'"),
                          ("command", "npm test -- $<args>"),
                          ("files", 'npx jest <files> \\"<args>\\"'),
                          ("files", "npx jest <files> `<args>`"),
                          ("tests", "npx jest -t <test> '<args>'"),
                          ("tests", "npx jest -t <test> $<args>")):
            for r in (self.validate_profile(profile(key, form)),
                      self.validate(profile(key, form).split("\n", 2)[2])):
                self.assertEqual(r.returncode, 1, (form, r.stdout, r.stderr))
                line = next((x for x in r.stderr.splitlines()
                             if f"gate[0].{key}: write <args> unquoted" in x), "")
                self.assertTrue(line.startswith("ERROR"), (form, r.stderr))
        # Unquoted, as a word of its own, it is fine in each.
        for key, form in (("command", "npm test -- <args>"),
                          ("files", "npx jest <files> <args>"),
                          ("tests", "npx jest <args> -t <test>")):
            r = self.validate_profile(profile(key, form))
            self.assertEqual(r.returncode, 0, (form, r.stdout, r.stderr))


class ProfilePathTest(GitRepoCase):
    def setUp(self):
        super().setUp()
        self.profiles = self.tmp / "profiles"

    def lookup(self, url=None, repo=None, env=None):
        if url is not None:
            self.git("remote", "add", "origin", url)
        environ = {**GIT_ENV, "AUTO_DEV_PROFILES_DIR": str(self.profiles), **(env or {})}
        return subprocess.run([sys.executable, str(SCRIPTS / "profile-path.py"),
                               str(repo or self.repo)],
                              capture_output=True, text=True, env=environ, check=False)

    def test_url_forms_share_one_path(self):
        expected = self.profiles / "github.com" / "acme" / "web-app.yml"
        for url in ("git@github.com:Acme/Web-App.git",
                    "https://github.com/acme/web-app",
                    "https://user:token@github.com/acme/web-app.git/",
                    "ssh://git@github.com:22/acme/web-app.git"):
            with self.subTest(url=url):
                if "origin" in self.git("remote"):
                    self.git("remote", "remove", "origin")
                r = self.lookup(url)
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertIn(f"NOT FOUND: {expected}", r.stdout)
                self.assertIn(f"DIR: {self.profiles}", r.stdout)

    def test_found(self):
        saved = self.profiles / "gitlab.com" / "acme" / "team" / "api.yml"
        saved.parent.mkdir(parents=True)
        saved.write_text("setup: []\n")
        r = self.lookup("git@gitlab.com:acme/team/api.git")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"FOUND: {saved}", r.stdout)

    def test_worktree_finds_the_same_profile(self):
        self.git("remote", "add", "origin", "git@github.com:acme/web-app.git")
        tree = self.tmp / "web-app-feature"
        self.git("worktree", "add", "-q", "-b", "feature", str(tree))
        self.assertIn(str(self.profiles / "github.com" / "acme" / "web-app.yml"),
                      self.lookup(repo=tree).stdout)

    def test_xdg_config_home(self):
        self.git("remote", "add", "origin", "git@github.com:acme/web-app.git")
        environ = {k: v for k, v in GIT_ENV.items() if k != "AUTO_DEV_PROFILES_DIR"}
        environ["XDG_CONFIG_HOME"] = str(self.tmp / "xdg")
        r = subprocess.run([sys.executable, str(SCRIPTS / "profile-path.py"), str(self.repo)],
                           capture_output=True, text=True, env=environ, check=False)
        self.assertIn(str(self.tmp / "xdg" / "auto-dev" / "profiles" / "github.com"), r.stdout)

    def test_no_origin(self):
        r = self.lookup()
        self.assertEqual(r.returncode, 2)
        self.assertIn("ERROR", r.stderr)

    def test_not_a_repo(self):
        r = self.lookup(repo=self.tmp / "nowhere")
        self.assertEqual(r.returncode, 2)

    def test_unsafe_segment_is_refused(self):
        r = self.lookup("https://github.com/acme/../../etc/passwd")
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("FOUND", r.stdout)


class SpawnTokensTest(unittest.TestCase):
    """spawn-tokens.py, the plugin's SubagentStop hook: run as Claude Code
    runs it, with the hook's JSON on stdin and a throwaway transcript."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        sys.path.insert(0, str(SCRIPTS))
        self.addCleanup(sys.path.remove, str(SCRIPTS))
        from lib import state as st
        self.ad = self.tmp / "wt" / ".auto-dev"
        state = st.new_state({"text": "t"}, {"name": "app"}, self.tmp / "wt",
                             "feat/due-dates", {}, 3)
        st.save(self.ad, state)
        self.metrics = self.tmp / "metrics"
        self.out = self.metrics / "app" / "feat-due-dates.tokens.jsonl"

    def transcript(self, prompt, *usages, extra=""):
        """A subagent transcript: the brief prompt, then one assistant line per
        usage (a repeated id is the same request, spread over two lines)."""
        lines = [{"type": "user", "message": {"role": "user", "content": prompt}}]
        for msg_id, usage in usages:
            lines.append({"type": "assistant", "message": {
                "id": msg_id, "role": "assistant", "usage": usage,
                "content": [{"type": "text", "text": "secret code"}]}})
        path = self.tmp / "agent-a1.jsonl"
        path.write_text("\n".join(json.dumps(x) for x in lines) + "\n" + extra)
        return path

    def hook(self, stdin):
        env = {**os.environ, "AUTO_DEV_METRICS_DIR": str(self.metrics)}
        return subprocess.run([sys.executable, str(SCRIPTS / "spawn-tokens.py")],
                              input=stdin, capture_output=True, text=True, env=env,
                              check=False, timeout=60)  # a walk that loops fails, not hangs

    def stop(self, transcript, agent="a1"):
        return self.hook(json.dumps({
            "hook_event_name": "SubagentStop", "session_id": "s1", "agent_id": agent,
            "agent_type": "auto-dev:auto-dev-coder",
            "agent_transcript_path": str(transcript)}))

    def usage(self, i, o, read, write):
        return {"input_tokens": i, "output_tokens": o, "cache_read_input_tokens": read,
                "cache_creation_input_tokens": write}

    def test_it_sums_the_transcript_s_usage_into_one_line(self):
        prompt = f"Your brief is at {self.ad}/briefs/coder-2.md. Read it first."
        path = self.transcript(prompt, ("m1", self.usage(2, 1, 10, 100)),
                               ("m1", self.usage(2, 40, 10, 100)),  # m1 again: counts once
                               ("m2", self.usage(3, 5, 110, 7)),
                               extra="{not json\n")
        r = self.stop(path)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = self.out.read_text().splitlines()
        self.assertEqual(len(lines), 1)
        line = json.loads(lines[0])
        from lib import metrics
        self.assertEqual(line["run"], metrics.run_key(self.ad))
        self.assertEqual(line["job"], "coder-2")
        self.assertEqual((line["session"], line["agent"]), ("s1", "a1"))
        self.assertEqual(line["usage"], {"input": 5, "output": 45, "cache_read": 120,
                                         "cache_write": 107})
        # Counts only: no prompt text, path or code.
        self.assertNotIn(str(self.tmp), lines[0])
        self.assertNotIn("secret", lines[0])

    def test_it_adds_the_agents_the_worker_spawned_at_any_depth(self):
        # A panelist's /code-review skill spawns an agent (c1), which spawns
        # another (g1). Claude Code writes them beside the worker's transcript,
        # each with a meta file naming its parent. An unrelated agent (x1), an
        # auto-dev worker (w2, which records its own line), what w2 spawned
        # (w3) and an agent whose transcript isn't written yet (n1) don't count.
        prompt = f"Your brief is at {self.ad}/briefs/code-reviewer-4.md. Read it first."
        path = self.transcript(prompt, ("m1", self.usage(1, 2, 3, 4)))

        def agent(name, parent, agent_type, *usages):
            (self.tmp / f"agent-{name}.meta.json").write_text(json.dumps(
                {"agentType": agent_type, "parentAgentId": parent}))
            if name == "a1":
                return  # the worker: its transcript is already written
            lines = [{"type": "assistant", "message": {"id": f"{name}-{i}", "usage": u}}
                     for i, u in enumerate(usages)]
            (self.tmp / f"agent-{name}.jsonl").write_text(
                "\n".join(json.dumps(x) for x in lines) + "\n")
        agent("a1", "zz", "auto-dev:auto-dev-code-reviewer")
        agent("c1", "a1", "general-purpose", self.usage(10, 20, 30, 40),
              self.usage(1, 1, 1, 1))
        agent("g1", "c1", "Explore", self.usage(100, 200, 300, 400))
        agent("x1", "zz", "general-purpose", self.usage(9999, 9999, 9999, 9999))
        agent("w2", "a1", "auto-dev:auto-dev-lookup", self.usage(7777, 7777, 7777, 7777))
        agent("w3", "w2", "general-purpose", self.usage(5555, 5555, 5555, 5555))
        agent("n1", "c1", "general-purpose")
        (self.tmp / "agent-n1.jsonl").unlink()
        (self.tmp / "agent-bad.meta.json").write_text("{not json")
        r = self.stop(path)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = json.loads(self.out.read_text().splitlines()[0])
        self.assertEqual(line["nested"], {"agents": 2, "usage": {
            "input": 111, "output": 221, "cache_read": 331, "cache_write": 441}})
        self.assertEqual(line["usage"], {"input": 112, "output": 223, "cache_read": 334,
                                         "cache_write": 445})

    def nested_agent(self, name, meta, *usages, transcript=None):
        (self.tmp / f"agent-{name}.meta.json").write_text(json.dumps(meta))
        if transcript is None:
            transcript = "\n".join(json.dumps({"type": "assistant", "message": {
                "id": f"{name}-{i}", "usage": u}}) for i, u in enumerate(usages)) + "\n"
        (self.tmp / f"agent-{name}.jsonl").write_text(transcript)

    def test_a_loop_in_the_meta_files_counts_each_agent_once(self):
        # The worker's own meta (no auto-dev type, as a hand-written one might
        # be) names its grandchild as its parent: the walk comes back to it.
        prompt = f"Your brief is at {self.ad}/briefs/reviewer-1.md. Read it first."
        path = self.transcript(prompt, ("m1", self.usage(1, 1, 1, 1)))
        own = path.read_text()
        self.nested_agent("a1", {"parentAgentId": "g1"}, transcript=own)
        self.nested_agent("c1", {"parentAgentId": "a1"}, self.usage(10, 10, 10, 10))
        self.nested_agent("g1", {"parentAgentId": "c1"}, self.usage(100, 100, 100, 100))
        r = self.stop(path)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = json.loads(self.out.read_text().splitlines()[0])
        self.assertEqual(line["nested"]["agents"], 2)
        self.assertEqual(line["usage"]["input"], 111)

    def test_a_bad_nested_file_never_costs_the_worker_its_own_line(self):
        prompt = f"Your brief is at {self.ad}/briefs/code-reviewer-1.md. Read it first."
        path = self.transcript(prompt, ("m1", self.usage(1, 2, 3, 4)))
        self.nested_agent("c1", {"parentAgentId": ["a1"]}, self.usage(9, 9, 9, 9))
        self.nested_agent("c2", {"parentAgentId": "a1"}, transcript=json.dumps(
            {"type": "assistant", "message": {"id": "x", "usage": {"input_tokens": "n/a"}}}))
        self.nested_agent("c3", {"parentAgentId": "a1"}, self.usage(10, 20, 30, 40))
        r = self.stop(path)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = json.loads(self.out.read_text().splitlines()[0])
        self.assertEqual(line["nested"], {"agents": 1, "usage": {
            "input": 10, "output": 20, "cache_read": 30, "cache_write": 40}})
        self.assertEqual(line["usage"]["input"], 11)

    def test_the_agent_id_comes_from_the_hook_or_else_the_file_name(self):
        prompt = f"Your brief is at {self.ad}/briefs/code-reviewer-1.md. Read it first."
        path = self.transcript(prompt, ("m1", self.usage(1, 1, 1, 1)))  # agent-a1.jsonl
        self.nested_agent("c1", {"parentAgentId": "a1"}, self.usage(10, 10, 10, 10))
        self.nested_agent("c9", {"parentAgentId": "h9"}, self.usage(100, 100, 100, 100))
        self.nested_agent("top", {"agentType": "general-purpose"}, self.usage(7, 7, 7, 7))
        self.stop(path, agent="h9")  # the hook's id wins over the file's
        self.hook(json.dumps({"session_id": "s1", "agent_type": "auto-dev:auto-dev-coder",
                              "agent_transcript_path": str(path)}))  # no id: the file's
        other = self.tmp / "worker.jsonl"
        other.write_text(path.read_text())
        self.hook(json.dumps({"session_id": "s1", "agent_type": "auto-dev:auto-dev-coder",
                              "agent_transcript_path": str(other)}))  # no id at all
        lines = [json.loads(x) for x in self.out.read_text().splitlines()]
        self.assertEqual([x["usage"]["input"] for x in lines], [101, 11, 1])
        self.assertEqual([x["nested"]["agents"] for x in lines], [1, 1, 0])

    def test_a_worker_that_spawned_nothing_has_no_nested_usage(self):
        prompt = f"Your brief is at {self.ad}/briefs/coder-1.md. Read it first."
        path = self.transcript(prompt, ("m1", self.usage(1, 2, 3, 4)))
        self.assertEqual(self.stop(path).returncode, 0)
        line = json.loads(self.out.read_text().splitlines()[0])
        self.assertEqual(line["nested"]["agents"], 0)
        self.assertEqual(line["usage"], {"input": 1, "output": 2, "cache_read": 3,
                                         "cache_write": 4})

    def test_a_continued_worker_s_line_names_its_latest_job(self):
        # `next` sent coder #3, a follow-up, to the agent that did coder #2: its
        # transcript holds both prompts, and the line is the later job's.
        path = self.transcript(f"Your brief is at {self.ad}/briefs/coder-2.md. Read it first.",
                               ("m1", self.usage(1, 1, 1, 1)))
        lines = [json.loads(x) for x in path.read_text().splitlines()]
        lines.insert(2, {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1",
             "content": f"Your brief is at {self.ad}/briefs/lookup-9.md."}]}})
        lines.append({"type": "user", "message": {"role": "user", "content": (
            "The coordinator sent a message while you were working:\n"
            f"Your brief is at {self.ad}/briefs/coder-3.md. If you did coder #2 earlier "
            f"in this conversation, read only {self.ad}/briefs/coder-3.continue.md "
            "instead.")}})
        lines.append({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t2",
             "content": f"Your brief is at {self.ad}/briefs/lookup-8.md."}]}})
        path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
        self.assertEqual(self.stop(path).returncode, 0)
        line = json.loads(self.out.read_text().splitlines()[0])
        self.assertEqual(line["job"], "coder-3")  # never a tool's result

    def test_a_second_stop_appends_a_line(self):
        prompt = f"Your brief is at {self.ad}/briefs/plan-critic-1.md. Read it first."
        path = self.transcript(prompt, ("m1", self.usage(1, 1, 1, 1)))
        self.stop(path)
        self.stop(path)
        lines = [json.loads(x) for x in self.out.read_text().splitlines()]
        self.assertEqual([x["job"] for x in lines], ["plan-critic-1", "plan-critic-1"])

    def test_it_exits_0_and_writes_nothing_when_it_can_t_read_a_run(self):
        no_brief = self.transcript("Look up where dates are parsed.",
                                   ("m1", self.usage(1, 1, 1, 1)))
        no_run = self.transcript(f"Your brief is at {self.tmp}/elsewhere/briefs/lookup-1.md.",
                                 ("m1", self.usage(1, 1, 1, 1)))
        for stdin in ("", "not json", "[]", json.dumps({"agent_id": "a1"}),
                      json.dumps({"agent_transcript_path": str(self.tmp / "missing.jsonl")})):
            with self.subTest(stdin=stdin):
                r = self.hook(stdin)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("nothing written", r.stderr)
        for path in (no_brief, no_run):
            with self.subTest(path=path):
                r = self.stop(path)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("nothing written", r.stderr)
        malformed = self.tmp / "bad.jsonl"
        malformed.write_bytes(b"\xff\xfe garbage")
        r = self.stop(malformed)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
