"""Tests of tests/mutation/scope.py, which picks the files to mutate and the tests of each one."""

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


def completed(returncode=0, stdout=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")


def scope_file(shell_tests):
    """A scope.py whose SHELL_TESTS is shell_tests, after a docstring, an import and another assignment."""
    return f'"""Scope."""\n\nimport re\n\nSHELL_LIBRARY = "tests/shell/lib.sh"\nSHELL_TESTS = {shell_tests!r}\n'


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


class TestCommandsTest(unittest.TestCase):
    def test_python_runs_the_whole_suite_until_the_first_failure(self):
        self.assertEqual(
            scope.test_commands("virtual_monitor/edid.py"),
            [[sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "--failfast"]],
        )

    def test_a_script_runs_its_shell_tests(self):
        self.assertEqual(
            scope.test_commands("scripts/keep-session.sh"),
            [["bash", "tests/shell/test_keep_session.sh"], ["bash", "tests/shell/test_install_session.sh"]],
        )


class ChangedFilesTest(unittest.TestCase):
    def test_runs_git_in_the_root(self):
        with mock.patch("subprocess.run", return_value=completed()) as run:
            scope.git(ROOT, "status", "--short")

        run.assert_called_once_with(["git", "status", "--short"], cwd=ROOT, capture_output=True, text=True)

    def test_lists_the_changed_and_the_untracked_files(self):
        answers = [completed(), completed(stdout="a.py\nb c.sh\n"), completed(stdout="new.py\n")]
        with mock.patch.object(scope, "git", side_effect=answers) as git:
            self.assertEqual(scope.changed_files(ROOT, "base"), ["a.py", "b c.sh", "new.py"])

        self.assertEqual(
            git.call_args_list,
            [
                mock.call(ROOT, "rev-parse", "--verify", "--quiet", "base^{commit}"),
                mock.call(ROOT, "diff", "--name-only", "base"),
                mock.call(ROOT, "ls-files", "--others", "--exclude-standard"),
            ],
        )

    def test_an_unknown_base_gives_none(self):
        with mock.patch.object(scope, "git", return_value=completed(returncode=1)) as git:
            self.assertIsNone(scope.changed_files(ROOT, "base"))

        git.assert_called_once()


class ShellTestsChangedTest(unittest.TestCase):
    """git answers as it would where scope.py changed since base, which held it as shown says."""

    def changed(self, shown, diff=f"{scope.SCOPE}\n", untracked=""):
        answers = [completed(), completed(stdout=diff), completed(stdout=untracked), shown]
        with mock.patch.object(scope, "git", side_effect=answers) as git:
            changed = scope.changed_files(ROOT, "base")

        self.assertEqual(git.call_args_list[-1], mock.call(ROOT, "show", "base:tests/mutation/scope.py"))
        return changed

    def test_a_script_whose_tests_changed_comes_as_if_changed(self):
        base = {**scope.SHELL_TESTS, "scripts/set-edid.sh": ("tests/shell/test_set_edid.sh",)}
        changed = self.changed(completed(stdout=scope_file(base)))
        self.assertEqual(changed, [scope.SCOPE, "scripts/set-edid.sh"])
        self.assertEqual(scope.affected(ROOT, changed), [scope.SCOPE, "scripts/set-edid.sh"])

    def test_a_script_new_in_the_list_comes_as_if_changed(self):
        base = {script: tests for script, tests in scope.SHELL_TESTS.items() if script != "scripts/auto-login.sh"}
        self.assertEqual(self.changed(completed(stdout=scope_file(base))), [scope.SCOPE, "scripts/auto-login.sh"])

    def test_the_same_tests_bring_no_script(self):
        self.assertEqual(self.changed(completed(stdout=scope_file(scope.SHELL_TESTS))), [scope.SCOPE])

    def test_every_script_comes_when_the_base_has_no_scope_file(self):
        # git show fails on a path the revision does not have; here scope.py is new, so untracked
        changed = self.changed(completed(returncode=128), diff="", untracked=f"{scope.SCOPE}\n")
        self.assertEqual(changed, [scope.SCOPE, *SHELL])

    def test_every_script_comes_when_the_base_has_no_shell_tests(self):
        without_list = '"""Scope."""\n\nimport re\n\nSHELL_LIBRARY = "tests/shell/lib.sh"\n'
        self.assertEqual(self.changed(completed(stdout=without_list)), [scope.SCOPE, *SHELL])

    def test_the_base_is_not_read_when_the_scope_did_not_change(self):
        answers = [completed(), completed(stdout="README.md\n"), completed()]
        with mock.patch.object(scope, "git", side_effect=answers) as git:
            self.assertEqual(scope.changed_files(ROOT, "base"), ["README.md"])

        self.assertEqual(git.call_count, 3)


class AffectedTest(unittest.TestCase):
    def test_a_changed_source_is_mutated(self):
        self.assertEqual(scope.affected(ROOT, ["virtual_monitor/edid.py"]), ["virtual_monitor/edid.py"])
        self.assertEqual(scope.affected(ROOT, ["tests/mutation/gate.py"]), ["tests/mutation/gate.py"])
        self.assertEqual(scope.affected(ROOT, ["scripts/set-edid.sh"]), ["scripts/set-edid.sh"])

    def test_the_python_mutants_pull_in_every_python_source(self):
        self.assertEqual(scope.affected(ROOT, ["tests/mutation/python_mutants.py"]), PYTHON)

    def test_the_other_gate_files_pull_in_no_script(self):
        # Mutating every script takes hours; the scheduled run that mutates everything covers them
        for path in ("tests/mutation/shell_mutants.py", "tests/mutation/runner.py", "tests/shell/shell_coverage.py"):
            with self.subTest(path=path):
                self.assertEqual(scope.affected(ROOT, [path]), [path])

    def test_a_python_test_pulls_in_the_sources_it_imports(self):
        package = ["virtual_monitor/__init__.py", "virtual_monitor/__main__.py"]
        self.assertEqual(scope.affected(ROOT, ["tests/test_session.py"]), [*package, "virtual_monitor/session.py"])

    def test_a_snapshot_pulls_in_what_the_interface_texts_test_imports(self):
        snapshot = scope.affected(ROOT, ["tests/snapshots/messages.txt"])
        self.assertEqual(snapshot, scope.affected(ROOT, [scope.SNAPSHOT_TEST]))
        self.assertIn("virtual_monitor/window.py", snapshot)
        self.assertNotIn("virtual_monitor/session.py", snapshot)

    def test_a_python_helper_pulls_in_every_python_source(self):
        self.assertEqual(scope.affected(ROOT, ["tests/fake_gi.py"]), PYTHON)

    def test_the_shell_library_pulls_in_every_script(self):
        self.assertEqual(scope.affected(ROOT, ["tests/shell/lib.sh"]), SHELL)

    def test_a_shell_test_or_its_snapshot_pulls_in_its_scripts(self):
        self.assertEqual(
            scope.affected(ROOT, ["tests/shell/test_install_session.sh"]),
            ["scripts/install-session.sh", "scripts/keep-session.sh"],
        )
        self.assertEqual(scope.affected(ROOT, ["tests/shell/snapshots/test_get.txt"]), ["get.sh", "install.sh"])

    def test_a_deleted_test_pulls_in_the_code_it_tested_and_a_deleted_source_nothing(self):
        self.assertEqual(scope.affected(ROOT, ["tests/test_gone.py"]), PYTHON)
        self.assertEqual(scope.affected(ROOT, ["tests/shell/test_set_edid.sh"]), ["scripts/set-edid.sh"])
        self.assertEqual(scope.affected(ROOT, ["virtual_monitor/gone.py", "scripts/gone.sh"]), [])

    def test_a_shell_test_in_no_list_pulls_in_every_script(self):
        # Deleted, it is gone from SHELL_TESTS too, so the scripts it tested are not known
        self.assertEqual(scope.affected(ROOT, ["tests/shell/test_gone.sh"]), SHELL)
        self.assertEqual(scope.affected(ROOT, ["tests/shell/snapshots/test_gone.txt"]), SHELL)

    def test_other_files_pull_in_nothing(self):
        changed = ["README.md", "tests/run.sh", "tests/boot/run.sh", "tests/shell/notes.txt", "tests/other/test_a.py"]
        self.assertEqual(scope.affected(ROOT, changed), [])

    def test_keeps_the_order_of_everything_without_repeats(self):
        changed = ["scripts/set-edid.sh", "virtual_monitor/edid.py", "scripts/set-edid.sh"]
        self.assertEqual(scope.affected(ROOT, changed), ["virtual_monitor/edid.py", "scripts/set-edid.sh"])


class TestedSourcesTest(unittest.TestCase):
    SOURCES = [
        "virtual-monitor.py",
        "virtual_monitor/__init__.py",
        "virtual_monitor/__main__.py",
        "virtual_monitor/cli.py",
        "virtual_monitor/edid.py",
        "tests/mutation/__main__.py",
        "tests/shell/shell_coverage.py",
        "scripts/set-edid.sh",
    ]

    def sources_of(self, code):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "tests").mkdir()
            (root / "tests/test_example.py").write_text(code)
            return scope.tested_sources(root, "tests/test_example.py", self.SOURCES)

    def test_a_from_import_names_the_module_and_its_package(self):
        self.assertEqual(
            self.sources_of("from virtual_monitor import cli\n"),
            ["virtual_monitor/__init__.py", "virtual_monitor/__main__.py", "virtual_monitor/cli.py"],
        )

    def test_an_import_names_the_module_and_its_packages(self):
        self.assertEqual(
            self.sources_of("import virtual_monitor.edid as edid\n"),
            ["virtual_monitor/__init__.py", "virtual_monitor/__main__.py", "virtual_monitor/edid.py"],
        )

    def test_a_string_names_a_module_or_a_file(self):
        """runpy runs a module or a file by its name."""
        code = 'runpy.run_module("tests.mutation")\nrunpy.run_path(ROOT / "shell_coverage.py")\nLAUNCHER = "virtual-monitor.py"\n'
        self.assertEqual(self.sources_of(code), ["virtual-monitor.py", "tests/mutation/__main__.py", "tests/shell/shell_coverage.py"])

    def test_names_nothing_else(self):
        self.assertEqual(self.sources_of('import os\nfrom . import helpers\nCOUNT = 3\nNAME = "cli"\nimport virtual_monitor_extra\n'), [])

    def test_a_deleted_test_pulls_in_every_python_source(self):
        self.assertEqual(scope.tested_sources(ROOT, "tests/test_gone.py", self.SOURCES), self.SOURCES[:-1])

    def test_source_names(self):
        self.assertEqual(scope.source_names("virtual_monitor/cli.py"), {"virtual_monitor.cli", "cli.py"})
        self.assertEqual(
            scope.source_names("virtual_monitor/__init__.py"), {"virtual_monitor.__init__", "__init__.py", "virtual_monitor"}
        )
        self.assertEqual(scope.source_names("virtual-monitor.py"), {"virtual-monitor", "virtual-monitor.py"})

    def test_dotted_prefixes(self):
        self.assertEqual(scope.dotted_prefixes("a.b.c"), {"a", "a.b", "a.b.c"})


class ShellTestTest(unittest.TestCase):
    def test_finds_the_test_of_a_test_or_snapshot(self):
        self.assertEqual(scope.shell_test("tests/shell/test_set_edid.sh"), "tests/shell/test_set_edid.sh")
        self.assertEqual(scope.shell_test("tests/shell/snapshots/test_set_edid.txt"), "tests/shell/test_set_edid.sh")

    def test_other_paths_have_none(self):
        for path in ("tests/shell/lib.sh", "tests/shell/test_set_edid.py", "other/tests/shell/test_a.sh", "tests/shell/test_a.sh.bak"):
            with self.subTest(path=path):
                self.assertIsNone(scope.shell_test(path))


if __name__ == "__main__":
    unittest.main()
