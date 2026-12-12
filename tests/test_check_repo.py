"""Tests for tools/check-repo.py, the check that the repo's files agree."""

import importlib.util
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOL = ROOT_DIR / "tools" / "check-repo.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("check_repo", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CheckRepoTest(unittest.TestCase):
    def test_repo_passes(self):
        result = subprocess.run([sys.executable, str(TOOL)],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_file_the_docs_name_must_exist(self):
        tool = load_tool()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bench").mkdir()
            (root / "bench" / "drive.py").write_text("x\n")
            doc = root / "README.md"
            doc.write_text("See `bench/drive.py`, `bench/` and `tools/gone.py`; branch "
                           "`docs/readme-refresh` is a name, not a path.\n")
            tool.check_paths((doc,), root)
        self.assertEqual(tool.errors, ["README.md: names tools/gone.py, which does not exist"])

    def test_plugin_metadata_must_agree_and_carry_a_version(self):
        tool = load_tool()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".claude-plugin").mkdir()
            (root / ".claude-plugin" / "plugin.json").write_text(
                '{"name": "x", "version": "7.0", "description": "a"}')
            (root / ".claude-plugin" / "marketplace.json").write_text(
                '{"plugins": [{"name": "x", "description": "b"}]}')
            tool.ROOT = root
            tool.check_plugin_metadata()
        self.assertEqual(len(tool.errors), 2, tool.errors)
        self.assertIn("different plugin descriptions", tool.errors[0])
        self.assertIn("is not X.Y.Z", tool.errors[1])

    def test_a_skill_without_a_name_fails(self):
        tool = load_tool()
        with tempfile.TemporaryDirectory() as tmp:
            skill = Path(tmp) / "x" / "SKILL.md"
            skill.parent.mkdir()
            skill.write_text("---\ndescription: does a thing\n---\n\n# x\n")
            tool.check_skills(Path(tmp))
        self.assertEqual(len(tool.errors), 1, tool.errors)
        self.assertIn("has no name", tool.errors[0])

    def check_files(self, files):
        tool = load_tool()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            for name, text in files.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(text, encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "tracked.md"], check=False)
            tool.check_personal_paths(root)
        return tool.errors

    def test_paths_a_tool_fixes_pass(self):
        text = ("ln -s /path/to/auto-dev/agents ~/.claude/agents\n"
                "Save to `~/.config/auto-dev/profiles` or `~/…`; see /usr/home/x.\n"
                "Or `$HOME/.config`, and https://example.com/home/page.\n")
        self.assertEqual(self.check_files({"tracked.md": text}), [])

    def test_a_personal_path_fails_in_tracked_and_untracked_files(self):
        # Built from parts so this file doesn't trip the check itself.
        home = "/Users" + "/alice/auto-dev"
        errors = self.check_files({
            "tracked.md": "ln -s ~" + "/Dev/auto-dev/agents ~/.claude/agents\n",
            "docs/new.md": "x\nclone into /home" + "/bob/src\n",
            "a.py": f"ROOT = '{home}'\nWIN = r'C:\\Users" + "\\carol'\n"
                    "FWD = 'C:/Users" + "/dan'\nENV = '$HOME" + "/src'\n",
        })
        self.assertEqual(len(errors), 6, errors)
        self.assertIn("names /Users" + "/alice,", errors[0])
        for where in ("tracked.md:1:", "docs/new.md:2:", "a.py:1:", "a.py:2:", "a.py:3:",
                      "a.py:4:"):
            self.assertTrue(any(e.startswith(where) for e in errors), (where, errors))

    def test_an_ignored_file_is_not_checked(self):
        errors = self.check_files({".gitignore": "*.local.md\n",
                                   "plan.local.md": "/Users" + "/alice\n"})
        self.assertEqual(errors, [])

    def check_frontmatter(self, frontmatter):
        tool = load_tool()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "SKILL.md"
            path.write_text(f"---\nname: x\n{frontmatter}\n---\n\n# x\n",
                            encoding="utf-8")
            tool.check_skill_description(path)
        return tool.errors

    def check_description(self, length):
        description = ("word " * length)[:length - 1] + "."
        folded = textwrap.indent(textwrap.fill(description, 76), "  ")
        return self.check_frontmatter(f"description: >-\n{folded}")

    def test_description_at_the_limit_passes(self):
        self.assertEqual(self.check_description(1024), [])

    def test_description_over_the_limit_fails(self):
        errors = self.check_description(1025)
        self.assertEqual(len(errors), 1)
        self.assertIn("1025 characters", errors[0])

    def test_description_is_read_as_yaml_reads_it(self):
        tool = load_tool()
        cases = {
            "description: >-\n  one two\n  three\n\n  four": "one two three\nfour",
            "description: >\n  one\n  two": "one two\n",
            "description: 'it''s one line'": "it's one line",
            'description: "one line"': "one line",
            "description: plain line": "plain line",
        }
        for frontmatter, want in cases.items():
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "SKILL.md"
                path.write_text(f"---\n{frontmatter}\nname: x\n---\n", encoding="utf-8")
                self.assertEqual(tool.skill_description(path), want, frontmatter)

    def test_unreadable_or_missing_description_fails(self):
        for frontmatter in ("description: >+\n  kept", "description: |\n  literal",
                            "description: >2-\n  indented", "description: >-  # note\n  x",
                            "description: plain\n  continued", "description:\n  next line",
                            "summary: no description"):
            errors = self.check_frontmatter(frontmatter)
            self.assertEqual(len(errors), 1, frontmatter)
            self.assertIn("no description this check can read", errors[0])


if __name__ == "__main__":
    unittest.main()
