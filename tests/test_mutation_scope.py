"""Tests of tests/mutation/scope.py, which picks the lines to mutate and the tests of each file."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.mutation import scope

ROOT = Path(__file__).resolve().parent.parent
PYTHON = scope.python_sources(ROOT)
SHELL = list(scope.SHELL_TESTS)
WHOLE_SUITE = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "--failfast"]


def completed(returncode=0, stdout=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")


class SourcesTest(unittest.TestCase):
    def test_python_sources_are_the_code_and_the_test_tools(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for path in (
                "virtual-monitor.py",
                "virtual_monitor/b.py",
                "virtual_monitor/a.py",
                "virtual_monitor/notes.txt",
                "tests/shell/shell_coverage.py",
                "tests/mutation/gate.py",
                "tests/test_sample.py",
                "other.py",
            ):
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text("")

            self.assertEqual(
                scope.python_sources(root),
                [
                    "tests/mutation/gate.py",
                    "tests/shell/shell_coverage.py",
                    "virtual-monitor.py",
                    "virtual_monitor/a.py",
                    "virtual_monitor/b.py",
                ],
            )

    def test_everything_is_the_python_sources_then_the_scripts(self):
        self.assertEqual(scope.everything(ROOT), [*PYTHON, *SHELL])

    def test_every_script_and_every_shell_test_is_listed(self):
        scripts = {"get.sh", "install.sh", *(path.relative_to(ROOT).as_posix() for path in ROOT.glob("scripts/*.sh"))}
        tests = {path.relative_to(ROOT).as_posix() for path in ROOT.glob("tests/shell/test_*.sh")}
        self.assertEqual(set(scope.SHELL_TESTS), scripts)
        self.assertEqual({test for listed in scope.SHELL_TESTS.values() for test in listed}, tests)

    def test_every_python_source_has_its_test_file_listed(self):
        self.assertEqual(list(scope.PYTHON_TESTS), PYTHON)
        for source, tests in scope.PYTHON_TESTS.items():
            with self.subTest(source=source):
                self.assertEqual([test for test in tests if not (ROOT / test).is_file()], [])
                self.assertNotEqual(tests, ())


class TestCommandsTest(unittest.TestCase):
    def test_python_runs_the_test_file_of_the_source_then_the_whole_suite(self):
        self.assertEqual(
            scope.test_commands("virtual_monitor/edid.py"),
            [[sys.executable, "-m", "unittest", "tests/test_edid.py", "--failfast"], WHOLE_SUITE],
        )

    def test_a_python_source_not_listed_runs_the_whole_suite_alone(self):
        self.assertEqual(scope.test_commands("virtual_monitor/new.py"), [WHOLE_SUITE])

    def test_every_listed_test_file_runs_in_the_order_listed(self):
        with mock.patch.dict(scope.PYTHON_TESTS, {"a.py": ("tests/test_a.py", "tests/test_b.py")}):
            commands = scope.test_commands("a.py")

        self.assertEqual(
            commands,
            [
                [sys.executable, "-m", "unittest", "tests/test_a.py", "--failfast"],
                [sys.executable, "-m", "unittest", "tests/test_b.py", "--failfast"],
                WHOLE_SUITE,
            ],
        )

    def test_a_script_runs_its_shell_tests(self):
        self.assertEqual(
            scope.test_commands("scripts/keep-session.sh"),
            [["bash", "tests/shell/test_keep_session.sh"], ["bash", "tests/shell/test_install_session.sh"]],
        )


class GitTest(unittest.TestCase):
    def test_runs_git_in_the_root(self):
        with mock.patch("subprocess.run", return_value=completed()) as run:
            scope.git(ROOT, "status", "--short")

        run.assert_called_once_with(["git", "status", "--short"], cwd=ROOT, capture_output=True, text=True)


class ChangedLinesTest(unittest.TestCase):
    def changed(self, diffs, untracked=""):
        """The changed lines where git diff prints diffs[file] for each file, and the calls of git."""
        answers = [completed(), completed(stdout=untracked), *(completed(stdout=diff) for diff in diffs.values())]
        with mock.patch.object(scope, "everything", return_value=["a.py", "b.sh", "new.py"]):
            with mock.patch.object(scope, "git", side_effect=answers) as git:
                return scope.changed_lines(ROOT, "base"), git.call_args_list

    def test_gives_the_lines_of_each_changed_file(self):
        changed, calls = self.changed({"a.py": "@@ -1 +1,2 @@\n", "b.sh": "@@ -3,0 +4 @@\n", "new.py": "@@ -0,0 +1 @@\n"})
        self.assertEqual(changed, {"a.py": {1, 2}, "b.sh": {4}, "new.py": {1}})
        self.assertEqual(
            calls[:3],
            [
                mock.call(ROOT, "rev-parse", "--verify", "--quiet", "base^{commit}"),
                mock.call(ROOT, "ls-files", "--others", "--exclude-standard"),
                mock.call(ROOT, "diff", "--no-color", "--no-ext-diff", "--unified=0", "base", "--", "a.py"),
            ],
        )

    def test_a_file_unchanged_or_with_lines_only_deleted_is_left_out(self):
        changed, _calls = self.changed({"a.py": "", "b.sh": "@@ -1,2 +0,0 @@\n", "new.py": "@@ -1 +1 @@\n"})
        self.assertEqual(changed, {"new.py": {1}})

    def test_an_untracked_file_is_new_as_a_whole(self):
        changed, calls = self.changed({"a.py": "", "b.sh": ""}, untracked="notes.txt\nnew.py\n")
        self.assertEqual(changed, {"new.py": None})
        self.assertEqual(len(calls), 4)

    def test_an_unknown_base_gives_none(self):
        with mock.patch.object(scope, "git", return_value=completed(returncode=1)) as git:
            self.assertIsNone(scope.changed_lines(ROOT, "base"))

        git.assert_called_once()
