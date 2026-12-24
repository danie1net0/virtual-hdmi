"""Tests of tests/mutation/runner.py, which runs the tests against each mutant."""

import contextlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.mutation import Mutant, runner, scope

PASSES = [sys.executable, "-c", "import sample, sys; sys.exit(sample.VALUE != 1)"]
KILLED = Mutant("sample.py", 1, "1 -> 2", "VALUE = 2\n")
SURVIVOR = Mutant("sample.py", 1, "same", "VALUE = 1  # same\n")
BROKEN = Mutant("sample.py", 1, "broken", "VALUE =\n")


# 2001: the project's files are older than a run, which then changes the time of what it writes
OLD = 1_000_000_000


def python(code):
    return [sys.executable, "-c", code]


def aged(folder):
    """Gives everything in folder an old time, as the files of the project have: a run then changes
    the time of what it writes, also where the clock ticks every few milliseconds (Linux)."""
    for path in folder.rglob("*"):
        os.utime(path, (OLD, OLD), follow_symlinks=False)


def refused_path(folder):
    """The PATH of the tests in folder: the commands that refuse to run as root, then the shell's."""
    return f"{folder.parent / (folder.name + '-refusing')}{os.pathsep}{os.environ['PATH']}"


class ProjectTest(unittest.TestCase):
    """A project with one source, sample.py, whose test passes while VALUE is 1."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # In a folder of its own: the commands get a home next to it
        self.root = Path(temporary.name) / "project"
        self.root.mkdir()
        (self.root / "sample.py").write_text("VALUE = 1\n")


class PassesTest(ProjectTest):
    def test_passes_when_every_command_passes(self):
        self.assertTrue(runner.passes(self.root, [PASSES, python("")], None))

    def test_stops_at_the_first_failure(self):
        commands = [python("raise SystemExit(1)"), python("open('ran', 'w')")]
        self.assertFalse(runner.passes(self.root, commands, None))
        self.assertFalse((self.root / "ran").exists())

    def test_a_command_past_the_timeout_raises(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            runner.passes(self.root, [python("import time; time.sleep(5)")], 0.2)

    def test_the_commands_write_no_bytecode(self):
        code = "import os, sys; sys.exit(os.environ.get('PYTHONDONTWRITEBYTECODE') != '1')"
        with mock.patch.dict(os.environ):
            os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
            self.assertTrue(runner.passes(self.root, [python(code)], None))

    def test_the_commands_write_temporary_files_next_to_the_copy(self):
        # A mutant killed after its timeout never runs the trap that removes its temporary files
        code = "import tempfile; print(tempfile.gettempdir())"
        variables = runner.environment(self.root)
        folder = self.root.parent / f"{self.root.name}-temporary"

        self.assertEqual(variables["TMPDIR"], str(folder))
        self.assertTrue(folder.is_dir())
        output = subprocess.run(python(code), env=variables, capture_output=True, text=True, check=True).stdout
        self.assertEqual(Path(output.strip()).resolve(), folder.resolve())

    def test_the_commands_neither_update_snapshots_nor_record_coverage(self):
        with mock.patch.dict(os.environ, {"UPDATE_SNAPSHOTS": "1", "COVERAGE": "/tmp/coverage"}):
            variables = runner.environment(self.root)

        self.assertNotIn("UPDATE_SNAPSHOTS", variables)
        self.assertNotIn("COVERAGE", variables)
        self.assertEqual(variables["PATH"], refused_path(self.root))

    def test_the_shell_tests_stop_at_their_first_failure(self):
        # One failure kills the mutant, and the rest of the file would only take time. Under the
        # gate itself, this test already runs with the variable set
        with mock.patch.dict(os.environ):
            os.environ.pop("STOP_AT_FIRST_FAILURE", None)
            variables = runner.environment(self.root)

        self.assertEqual(variables["STOP_AT_FIRST_FAILURE"], "1")

    def test_the_commands_write_in_a_home_of_the_copy_not_the_real_one(self):
        folders = {name: f"/real/{name}" for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME")}
        code = "import os, pathlib; pathlib.Path(os.path.expanduser('~/written')).write_text(repr(sorted(os.environ)))"
        with mock.patch.dict(os.environ, {"HOME": "/real/home", **folders}):
            self.assertTrue(runner.passes(self.root, [python(code)], None))

        written = (self.root.parent / "project-home" / "written").read_text()
        for name in folders:
            self.assertNotIn(repr(name), written)

    def test_sudo_doas_and_pkexec_refuse_to_run(self):
        # With passwordless sudo, a mutant that sends a test into install_edid would run the copy's
        # scripts/install-edid.sh on the real system
        variables = runner.environment(self.root)
        folder = self.root.parent / "project-refusing"
        self.assertEqual(variables["PATH"], refused_path(self.root))
        for name in ("sudo", "doas", "pkexec"):
            with self.subTest(name=name):
                self.assertEqual(shutil.which(name, path=variables["PATH"]), str(folder / name))
                run = subprocess.run([folder / name, "true"], env=variables, capture_output=True, text=True)
                self.assertEqual(
                    (run.returncode, run.stdout, run.stderr),
                    (1, "", f"{name}: refused, the mutation gate runs nothing as root\n"),
                )

        self.assertEqual(sorted(path.name for path in folder.iterdir()), ["doas", "pkexec", "sudo"])

    def test_the_refusing_commands_come_before_the_default_path_too(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PATH")
            variables = runner.environment(self.root)

        self.assertEqual(variables["PATH"], f"{self.root.parent / 'project-refusing'}{os.pathsep}{os.defpath}")

    def test_a_timeout_kills_the_processes_the_command_started(self):
        command = ["bash", "-c", "sleep 30 & echo $! > child; wait"]
        start = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            runner.passes(self.root, [command], 1)

        self.assertLess(time.monotonic() - start, 10, "the command ran on past the timeout")

        child = int((self.root / "child").read_text())
        self.assertTrue(wait_until_gone(child), "the command's child still runs")


# Takes 300 MB of memory, in a process the command starts
ALLOCATES = ["bash", "-c", '"$1" -c "bytearray(300 * 1024 * 1024)"', "bash", sys.executable]


class MemoryLimitTest(ProjectTest):
    def test_a_command_runs_under_two_gigabytes_of_data_memory(self):
        self.assertEqual(
            runner.memory_limited(["python3", "-m", "unittest"]),
            ["bash", "-c", 'ulimit -d "$1"; shift; exec "$@"', "bash", "2097152", "python3", "-m", "unittest"],
        )

    @unittest.skipUnless(sys.platform == "linux", "only Linux counts the memory a process maps against the data limit")
    def test_a_process_the_command_starts_fails_past_the_limit(self):
        with mock.patch.object(runner, "MEMORY_LIMIT_KILOBYTES", 200 * 1024):
            self.assertFalse(runner.passes(self.root, [ALLOCATES], None))

    def test_a_command_within_the_limit_passes(self):
        with mock.patch.object(runner, "MEMORY_LIMIT_KILOBYTES", 600 * 1024):
            self.assertTrue(runner.passes(self.root, [ALLOCATES], None))


def wait_until_gone(process_id):
    """True once no process has process_id (a killed orphan is reaped by init), within five seconds."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if not process_exists(process_id):
            return True

        time.sleep(0.05)

    return False


def process_exists(process_id):
    """True while process_id runs. A killed process nobody reaped is a zombie and counts as gone: in a
    container whose PID 1 is the test run, as `docker run` without --init, the killed orphan stays one.
    The process may end between the two checks, which reading its state then says."""
    try:
        os.kill(process_id, 0)
        state = process_state(process_id)
    except ProcessLookupError:
        return False

    return state != "Z"


def process_state(process_id):
    """The state letter of process_id (Z for a zombie), Linux only; "" elsewhere, or when the process
    is already gone and the next check sees it. Raises ProcessLookupError while the process exits."""
    try:
        status = Path(f"/proc/{process_id}/stat").read_text()
    except FileNotFoundError:
        return ""

    # The name, in parentheses, may hold spaces; the state follows it
    return status.rpartition(")")[2].split()[0]


class ValidTest(unittest.TestCase):
    def test_python_must_compile(self):
        self.assertIs(runner.is_valid(Mutant("a.py", 1, "", "x = 1\n")), True)
        self.assertIs(runner.is_valid(Mutant("a.py", 1, "", "x =\n")), False)

    def test_shell_must_parse(self):
        self.assertIs(runner.is_valid(Mutant("a.sh", 1, "", "echo a\n")), True)
        self.assertIs(runner.is_valid(Mutant("a.sh", 1, "", "if then\n")), False)


class OutcomeTest(ProjectTest):
    def outcome(self, mutant, commands, timeout=None):
        """The outcome of mutant in the project, made a copy of an original as the gate makes them;
        checks that the run leaves the copy as it was."""
        aged(self.root)
        shutil.copytree(self.root, runner.original(self.root), symlinks=True)
        before = runner.states(self.root)
        with mock.patch.object(scope, "test_commands", return_value=commands) as test_commands:
            result = runner.outcome(self.root, mutant, timeout)

        self.assertEqual((self.root / "sample.py").read_text(), "VALUE = 1\n")
        self.assertEqual(runner.states(self.root), before, "the copy is as it was")
        return result, test_commands

    def test_a_mutant_that_fails_the_tests_is_killed(self):
        self.assertEqual(self.outcome(KILLED, [PASSES])[0], runner.KILLED)

    def test_a_mutant_that_passes_them_survived(self):
        self.assertEqual(self.outcome(SURVIVOR, [PASSES])[0], runner.SURVIVED)

    def test_the_tests_run_on_the_mutant(self):
        check = python("import sys; sys.exit(open('sample.py').read() != 'VALUE = 2\\n')")
        result, test_commands = self.outcome(KILLED, [check])
        self.assertEqual(result, runner.SURVIVED)
        test_commands.assert_called_once_with("sample.py")

    def test_a_mutant_that_hangs_timed_out(self):
        self.assertEqual(self.outcome(KILLED, [python("import time; time.sleep(5)")], 0.2)[0], runner.TIMED_OUT)

    def test_what_the_tests_add_is_removed_for_the_next_mutant(self):
        (self.root / "kept").mkdir()
        (self.root / "kept" / "file").write_text("kept\n")
        (self.root / "target").write_text("kept\n")
        add = python(
            "import os, pathlib; pathlib.Path('=').write_text('');"
            " pathlib.Path('new/inner').mkdir(parents=True); pathlib.Path('new/inner/file').write_text('');"
            " pathlib.Path('kept/added').write_text(''); os.symlink('target', 'link'); os.symlink('kept', 'folder link')"
        )
        self.outcome(KILLED, [add])
        self.assertEqual(sorted(path.name for path in self.root.rglob("*")), ["file", "kept", "sample.py", "target"])
        self.assertEqual((self.root / "target").read_text(), "kept\n", "a symbolic link is removed, not what it points to")
        self.assertEqual((self.root / "kept" / "file").read_text(), "kept\n")

    def test_what_the_tests_change_comes_back_from_the_original(self):
        # An install.sh mutant made the dev mode test make files of the copy executable
        (self.root / "script.sh").write_text("echo\n")
        (self.root / "script.sh").chmod(0o644)
        (self.root / "same size").write_text("aaaa\n")
        (self.root / "folder").mkdir()
        (self.root / "folder").chmod(0o755)
        change = python(
            "import os; os.chmod('script.sh', 0o755); open('same size', 'w').write('bbbb\\n');"
            " os.chmod('folder', 0o700); os.remove('sample.py')"
        )
        self.outcome(KILLED, [change])
        self.assertEqual((self.root / "same size").read_text(), "aaaa\n")
        self.assertEqual(stat.S_IMODE((self.root / "script.sh").stat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE((self.root / "folder").stat().st_mode), 0o755)

    def test_what_the_tests_remove_comes_back(self):
        (self.root / "kept" / "inner").mkdir(parents=True)
        (self.root / "kept" / "inner" / "file").write_text("kept\n")
        (self.root / "file link").symlink_to("sample.py")
        (self.root / "folder link").symlink_to("kept")
        remove = python(
            "import os, shutil; shutil.rmtree('kept'); os.remove('file link'); os.remove('folder link');"
            " os.mkdir('folder link'); open('file link', 'w').write('VALUE = 1\\n')"
        )
        self.outcome(KILLED, [remove])
        self.assertEqual((self.root / "kept" / "inner" / "file").read_text(), "kept\n")
        for name, target in (("file link", "sample.py"), ("folder link", "kept")):
            self.assertTrue((self.root / name).is_symlink(), f"{name} is a symbolic link again")
            self.assertEqual(os.readlink(self.root / name), target)

    def test_what_a_timed_out_mutant_added_is_removed_too(self):
        self.outcome(KILLED, [python("import pathlib, time; pathlib.Path('left').write_text(''); time.sleep(5)")], 0.5)
        self.assertFalse(os.path.lexists(self.root / "left"))

    def test_an_invalid_mutant_runs_nothing(self):
        result, test_commands = self.outcome(BROKEN, [PASSES])
        self.assertEqual(result, runner.INVALID)
        test_commands.assert_not_called()

    def test_a_file_gone_from_the_original_stops_with_its_name(self):
        # macOS removed a file no test reads (an empty __init__.py) from the original, in the temporary folder
        aged(self.root)
        shutil.copytree(self.root, runner.original(self.root), symlinks=True)
        (runner.original(self.root) / "sample.py").unlink()
        with mock.patch.object(scope, "test_commands", return_value=[PASSES]):
            with self.assertRaises(runner.MissingOriginal) as raised:
                runner.outcome(self.root, KILLED, None)

        self.assertEqual(str(raised.exception), str(runner.original(self.root) / "sample.py"))


class TimeoutsTest(unittest.TestCase):
    # a.py and b.py share the whole suite, and each has a test file of its own
    COMMANDS = {
        "a.py": [["python", "test_a"], ["python", "suite"]],
        "b.py": [["python", "test_b"], ["python", "suite"]],
        "c.sh": [["bash", "c"]],
    }

    def test_each_unmutated_command_runs_once_and_a_path_gets_the_time_of_all_of_its_own(self):
        # test_a takes 1 second, the suite 6, test_b 2 and the tests of c.sh 3
        clock = [0, 1, 10, 16, 20, 22, 30, 33]
        with mock.patch.object(scope, "test_commands", side_effect=self.COMMANDS.get), mock.patch.object(
            runner, "passes", return_value=True
        ) as passes, mock.patch("time.monotonic", side_effect=clock):
            limits = runner.timeouts(Path("folder"), ["a.py", "b.py", "c.sh"])

        self.assertEqual(limits, {"a.py": 70, "b.py": 80, "c.sh": 60})
        self.assertEqual(
            passes.call_args_list,
            [
                mock.call(Path("folder"), [["python", "test_a"]], None),
                mock.call(Path("folder"), [["python", "suite"]], None),
                mock.call(Path("folder"), [["python", "test_b"]], None),
                mock.call(Path("folder"), [["bash", "c"]], None),
            ],
        )

    def test_a_failing_unmutated_command_stops_everything(self):
        with mock.patch.object(scope, "test_commands", side_effect=self.COMMANDS.get), mock.patch.object(
            runner, "passes", side_effect=[True, False]
        ) as passes:
            with self.assertRaises(runner.BaselineFailure) as raised:
                runner.timeouts(Path("folder"), ["a.py", "b.py"])

        self.assertEqual(str(raised.exception), "a.py")
        self.assertEqual(passes.call_count, 2, "nothing runs after the command that failed")

    def test_the_unmutated_tests_leave_the_copy_as_it_was(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "0"
            folder.mkdir()
            (folder / "sample.py").write_text("VALUE = 1\n")
            aged(folder)
            shutil.copytree(folder, Path(temporary) / "original")
            before = runner.states(folder)
            command = python("import pathlib; pathlib.Path('added').write_text(''); pathlib.Path('sample.py').write_text('')")
            with mock.patch.object(scope, "test_commands", return_value=[command]):
                runner.timeouts(folder, ["sample.py"])

            self.assertEqual(runner.states(folder), before)
            self.assertEqual((folder / "sample.py").read_text(), "VALUE = 1\n")


class CopiesTest(ProjectTest):
    def test_copies_the_project_without_git_caches_or_coverage(self):
        for path in (".git/config", "__pycache__/sample.pyc", "tests/__pycache__/a.pyc", ".coverage", ".coverage.1", "tests/a.py"):
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text("")

        (self.root / "link").symlink_to("sample.py")
        aged(self.root)
        with tempfile.TemporaryDirectory() as temporary:
            folders = runner.copies(self.root, Path(temporary), 2)
            original = Path(temporary) / "original"
            self.assertEqual(folders, [Path(temporary) / "0", Path(temporary) / "1"])
            for folder in [original, *folders]:
                files = sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))
                self.assertEqual(files, ["link", "sample.py", "tests", "tests/a.py"])
                self.assertTrue((folder / "link").is_symlink())
                self.assertEqual(relative_states(folder), relative_states(original), "a copy keeps the times of the files")

            for folder in folders:
                self.assertEqual(runner.original(folder), original)

    def test_a_copy_takes_the_time_of_the_copy_as_its_access_time(self):
        # macOS removes the files of the temporary folder whose access and creation times are over
        # three days old, and the project's modification time sets the creation time back. The
        # original folder is read again to make the copies, which on Linux may set its access time to
        # the time of that read, so only the copies nobody reads afterwards show the exact time
        (self.root / "tests").mkdir()
        (self.root / "tests" / "__init__.py").write_text("")
        (self.root / "link").symlink_to("sample.py")
        aged(self.root)
        with tempfile.TemporaryDirectory() as temporary, mock.patch("time.time_ns", return_value=COPIED):
            folders = runner.copies(self.root, Path(temporary), 2)
            for folder in folders:
                for name in ("sample.py", "tests/__init__.py"):
                    with self.subTest(folder=folder.name, name=name):
                        status = (folder / name).stat()
                        self.assertEqual((status.st_atime_ns, status.st_mtime_ns), (COPIED, OLD * 10**9))

                self.assertTrue((folder / "link").is_symlink())


# 2096: the time of a copy, after the project's. In the future, so that it is never the time of a
# read of the file
COPIED = 4_000_000_000 * 10**9


def relative_states(folder):
    return {path.relative_to(folder): state for path, state in runner.states(folder).items()}


class RunTest(ProjectTest):
    def test_tests_every_mutant_and_reports_the_survivors(self):
        lines = []
        with mock.patch.object(scope, "test_commands", return_value=[PASSES]):
            results = runner.run(self.root, [KILLED, SURVIVOR, BROKEN, SURVIVOR], 2, report=lines.append)

        self.assertEqual(
            results, [(KILLED, runner.KILLED), (SURVIVOR, runner.SURVIVED), (BROKEN, runner.INVALID), (SURVIVOR, runner.SURVIVED)]
        )
        self.assertEqual(lines, ["SURVIVED sample.py:1 same", "SURVIVED sample.py:1 same"])

    def test_reports_on_the_standard_output_by_default(self):
        output = io.StringIO()
        with mock.patch.object(scope, "test_commands", return_value=[PASSES]), contextlib.redirect_stdout(output):
            runner.run(self.root, [SURVIVOR], 1)

        self.assertEqual(output.getvalue(), "SURVIVED sample.py:1 same\n")

    def test_failing_unmutated_tests_test_no_mutant(self):
        with mock.patch.object(scope, "test_commands", return_value=[python("raise SystemExit(1)")]):
            with self.assertRaises(runner.BaselineFailure):
                runner.run(self.root, [KILLED], 1, report=self.fail)


HANGS = Mutant("sample.py", 1, "hangs", "VALUE = 1  # hangs\n")
SLOW = Mutant("sample.py", 2, "slow", "VALUE = 1  # slow\n")


class AgainAloneTest(ProjectTest):
    """A mutant that timed out while the others ran is tested again alone, after them."""

    def run_mutants(self, outcomes, jobs=2):
        """(results, report lines, calls of outcome) of a run where each mutant has the outcomes of
        outcomes in turn, and every mutant may take 7 seconds."""
        remaining = {mutant: list(results) for mutant, results in outcomes.items()}
        calls = []
        lines = []

        def outcome(folder, mutant, timeout):
            calls.append((folder.name, mutant, timeout))
            return remaining[mutant].pop(0)

        with mock.patch.object(runner, "timeouts", return_value={"sample.py": 7}), mock.patch.object(
            runner, "outcome", side_effect=outcome
        ):
            results = runner.run(self.root, list(outcomes), jobs, report=lines.append)

        return results, lines, calls

    def test_a_mutant_that_passes_alone_survived(self):
        outcomes = {HANGS: [runner.TIMED_OUT, runner.SURVIVED], KILLED: [runner.KILLED], SURVIVOR: [runner.SURVIVED]}
        results, lines, calls = self.run_mutants(outcomes)

        self.assertEqual(results, [(HANGS, runner.SURVIVED), (KILLED, runner.KILLED), (SURVIVOR, runner.SURVIVED)])
        self.assertEqual(lines, ["SURVIVED sample.py:1 same", "SURVIVED sample.py:1 hangs"])
        self.assertEqual(sorted(mutant.description for _folder, mutant, _timeout in calls[:3]), ["1 -> 2", "hangs", "same"])
        self.assertEqual(calls[3:], [("0", HANGS, 7)], "only the timed out mutant runs again, after the others")

    def test_a_mutant_that_fails_alone_is_killed(self):
        results, lines, calls = self.run_mutants({HANGS: [runner.TIMED_OUT, runner.KILLED], SLOW: [runner.TIMED_OUT, runner.KILLED]})

        self.assertEqual(results, [(HANGS, runner.KILLED), (SLOW, runner.KILLED)])
        self.assertEqual(lines, [])
        self.assertEqual(calls[2:], [("0", HANGS, 7), ("0", SLOW, 7)])

    def test_a_mutant_that_times_out_alone_too_timed_out(self):
        results, lines, calls = self.run_mutants({HANGS: [runner.TIMED_OUT, runner.TIMED_OUT]}, jobs=1)

        self.assertEqual(results, [(HANGS, runner.TIMED_OUT)])
        self.assertEqual(lines, [])
        self.assertEqual(calls, [("0", HANGS, 7), ("0", HANGS, 7)])

    def test_the_tests_run_again_on_the_mutant(self):
        # The first run of the tests hangs and leaves a mark outside the copy; the second passes
        mark = self.root.parent / "ran once"
        hangs_once = python(
            "import pathlib, sys, time; mark = pathlib.Path(sys.argv[1]); first = not mark.exists(); mark.write_text('');"
            " time.sleep(5 * first); sys.exit(open('sample.py').read() != 'VALUE = 1  # hangs\\n')"
        )
        lines = []
        with mock.patch.object(scope, "test_commands", return_value=[[*hangs_once, str(mark)]]), mock.patch.object(
            runner, "timeouts", return_value={"sample.py": 1}
        ):
            results = runner.run(self.root, [HANGS], 1, report=lines.append)

        self.assertEqual(results, [(HANGS, runner.SURVIVED)])
        self.assertEqual(lines, ["SURVIVED sample.py:1 hangs"])


class SummaryTest(unittest.TestCase):
    def test_counts_each_outcome(self):
        outcomes = [runner.KILLED, runner.KILLED, runner.KILLED, runner.SURVIVED, runner.SURVIVED, runner.TIMED_OUT, runner.INVALID]
        self.assertEqual(
            runner.summary([(KILLED, outcome) for outcome in outcomes]),
            "Mutation: 7 mutants, 3 killed, 2 survived, 1 timed out, 1 invalid.",
        )


if __name__ == "__main__":
    unittest.main()
