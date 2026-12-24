"""
Runs the tests against every mutant, each in a copy of the project, and reports what survived.

The unmutated tests run first, each test command once: they must pass, and their time sets the
limit of each mutant run. A mutant that does not even parse (bash -n, compile) is invalid and runs
nothing.

The limit is measured with the tests running alone, while the mutants run several at once: on a
machine with fewer processors free than the jobs (a container under a CPU quota, two CI jobs on one
host) the tests of a mutant that survives can take longer than it. So a mutant that timed out runs
again alone once the others are done, with the same limit, and only one that times out then too
counts as timed out.
"""

import collections
import concurrent.futures
import contextlib
import os
import queue
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from pathlib import Path

from tests.mutation import scope

KILLED = "killed"
SURVIVED = "survived"
TIMED_OUT = "timed out"
INVALID = "invalid"
OUTCOMES = {True: SURVIVED, False: KILLED}
QUIET = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
IGNORED = shutil.ignore_patterns(".git", "__pycache__", ".coverage*")
# A mutant may make the tests slower, as a loop that waits longer; ten times the unmutated run, alone, is a hang
TIMEOUT_FACTOR = 10
MINIMUM_TIMEOUT_SECONDS = 60
# Variables that would make a mutant run rewrite the snapshots or the coverage data of the copy, or
# write where the real home's files are
LEFT_OUT = ("UPDATE_SNAPSHOTS", "COVERAGE", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME")
# Commands that run another one as root. With passwordless sudo, a mutant that sends a test into
# install_edid (the "negate if" of `if arguments.install_edid:` in cli.main) would run the copy's
# scripts/install-edid.sh on the real system, with no ROOT=
ROOT_COMMANDS = ("sudo", "doas", "pkexec")
# The copy of the project that the others are made from and that no test runs in
ORIGINAL = "original"
# The data memory each process of a test command may take, 2 GB in kilobytes. A mutant can make a
# test allocate without end: one of tests/shell/shell_coverage.py took 27 GB and the machine with it.
# The tests need under 256 MB. The limit is on the data and not on the address space (ulimit -v),
# which a program that starts one thread per processor reserves by the gigabyte on a large machine
MEMORY_LIMIT_KILOBYTES = 2 * 1024 * 1024
# What comes before a command to run it under a memory limit: the limit follows, then the command.
# The processes the command starts inherit it. Where the system refuses the limit, the command
# runs without one
MEMORY_LIMITED = ("bash", "-c", 'ulimit -d "$1"; shift; exec "$@"', "bash")


class BaselineFailure(Exception):
    """The tests fail without any mutant, so no mutant can be tested."""


class MissingOriginal(Exception):
    """A file is gone from the original, so a copy cannot be put back as it was."""


def home(folder):
    """A home folder of the copy's own, next to it. A mutant can write in the home: one of
    choice.configuration_folder that ignored XDG_CONFIG_HOME wrote the real ~/.config/virtual-monitor."""
    path = folder.parent / f"{folder.name}-home"
    path.mkdir(exist_ok=True)
    return path


def temporary_folder(folder):
    """A temporary folder of the copy's own, next to it: a mutant killed after its timeout leaves its
    temporary files behind, as the trap of a shell test that never ran."""
    path = folder.parent / f"{folder.name}-temporary"
    path.mkdir(exist_ok=True)
    return path


def refusing_folder(folder):
    """A folder of the copy's own, next to it, first in the PATH of the tests: its sudo, doas and
    pkexec refuse to run anything."""
    path = folder.parent / f"{folder.name}-refusing"
    path.mkdir(exist_ok=True)
    for name in ROOT_COMMANDS:
        refusing_command(path / name)

    return path


def refusing_command(path):
    path.write_text(f'#!/bin/sh\necho "{path.name}: refused, the mutation gate runs nothing as root" >&2\nexit 1\n')
    path.chmod(stat.S_IRWXU)


def environment(folder):
    variables = {name: value for name, value in os.environ.items() if name not in LEFT_OUT}

    # A cached bytecode file of one mutant could stand in for the next one, of the same size
    variables["PYTHONDONTWRITEBYTECODE"] = "1"
    variables["HOME"] = str(home(folder))
    variables["TMPDIR"] = str(temporary_folder(folder))
    variables["PATH"] = f"{refusing_folder(folder)}{os.pathsep}{variables.get('PATH', os.defpath)}"
    # One failure kills a mutant: the rest of a shell test file would only take time (see
    # tests/shell/lib.sh)
    variables["STOP_AT_FIRST_FAILURE"] = "1"
    return variables


def memory_limited(command):
    """The command that runs command under the memory limit."""
    return [*MEMORY_LIMITED, str(MEMORY_LIMIT_KILOBYTES), *command]


def exit_code(command, folder, timeout):
    """
    The exit code of command, run under the memory limit; after timeout, kills it with every process
    it started and raises subprocess.TimeoutExpired. A shell test runs the script under test as a
    grandchild, which a mutant can turn into an endless loop that would outlive the test.
    """
    with subprocess.Popen(
        memory_limited(command), cwd=folder, **QUIET, env=environment(folder), start_new_session=True
    ) as process:
        try:
            return process.wait(timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            raise


def passes(folder, commands, timeout):
    """True when every command passes in folder; raises subprocess.TimeoutExpired after timeout."""
    return all(exit_code(command, folder, timeout) == 0 for command in commands)


def compiles(mutant):
    try:
        compile(mutant.text, mutant.path, "exec")
    except SyntaxError:
        return False

    return True


def is_valid(mutant):
    if mutant.path.endswith(".py"):
        return compiles(mutant)

    return subprocess.run(["bash", "-n"], input=mutant.text, **QUIET, text=True).returncode == 0


def tested(folder, commands, timeout):
    try:
        survived = passes(folder, commands, timeout)
    except subprocess.TimeoutExpired:
        return TIMED_OUT

    return OUTCOMES[survived]


def outcome(folder, mutant, timeout):
    """What the tests in folder do with the mutant; folder is left as it was."""
    if not is_valid(mutant):
        return INVALID

    with restored(folder):
        (folder / mutant.path).write_text(mutant.text)
        return tested(folder, scope.test_commands(mutant.path), timeout)


@contextlib.contextmanager
def restored(folder):
    """
    Puts folder back as it was once the block ends: the copy serves the next mutant, and what one run
    left there could change the result of the next. Removes what the run added (a redirection turned
    into `>=` writes a file named `=`) and copies again from the original what it changed or removed:
    the mutated file, a file a test made executable.
    """
    before = states(folder)
    try:
        yield
    finally:
        remove_new(folder, before)
        copy_back_changed(folder, before)


def original(folder):
    """The copy of the project that folder was made from, next to it."""
    return folder.parent / ORIGINAL


def states(folder):
    """{path: its state} for everything in folder."""
    return {path: state(path) for path in folder.rglob("*")}


def state(path):
    """
    The mode, size and modification time of path; None once it is gone. The copies keep the times of
    the project's files, so a write in a run changes the time even where the clock ticks every few
    milliseconds (Linux).
    """
    try:
        status = path.lstat()
    except FileNotFoundError:
        return None

    return status.st_mode, status.st_size, status.st_mtime_ns


def remove_new(folder, before):
    for path in sorted(set(folder.rglob("*")) - set(before)):
        remove(path)


def remove(path):
    # Gone already when its folder, sorted first, was removed
    if not os.path.lexists(path):
        return

    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
        return

    path.unlink()


def copy_back_changed(folder, before):
    changed = sorted(path for path, previous in before.items() if state(path) != previous)
    # In that order a folder the run removed comes back before what was in it; in the reverse one it
    # takes its times after what came back in it changed them
    for path in changed:
        copy_back(original_of(folder, path), path)

    for path in reversed(changed):
        shutil.copystat(original_of(folder, path), path, follow_symlinks=False)


def original_of(folder, path):
    """The path of the original that path of folder was copied from; raises MissingOriginal when it
    is gone, as a cleaner of old temporary files removes it."""
    source = original(folder) / path.relative_to(folder)
    if not os.path.lexists(source):
        raise MissingOriginal(source)

    return source


def copy_back(source, path):
    """path with the contents of source; a folder keeps what is in it. A symbolic link stays one."""
    if source.is_dir() and not source.is_symlink():
        path.mkdir(exist_ok=True)
        return

    remove(path)
    shutil.copyfile(source, path, follow_symlinks=False)


def timeouts(folder, paths):
    """The seconds each test command of a mutant of each path may take: a multiple of what all its
    commands take without any mutant. Raises BaselineFailure when one of them fails."""
    commands_by_path = {path: [tuple(command) for command in scope.test_commands(path)] for path in paths}
    seconds = baseline_seconds(folder, commands_by_path)
    return {path: time_limit(seconds[command] for command in commands) for path, commands in commands_by_path.items()}


def time_limit(seconds):
    """The seconds a test command of a mutant may take, from those its commands take unmutated."""
    return max(MINIMUM_TIMEOUT_SECONDS, TIMEOUT_FACTOR * sum(seconds))


def baseline_seconds(folder, commands_by_path):
    """{command: the seconds it takes without any mutant} for the commands of {path: its commands}.
    A command that tests several paths, as the whole Python suite, runs once, for the first of them."""
    first_paths = {}
    for path, commands in commands_by_path.items():
        for command in commands:
            first_paths.setdefault(command, path)

    return {command: seconds_alone(folder, list(command), path) for command, path in first_paths.items()}


def seconds_alone(folder, command, path):
    start = time.monotonic()
    with restored(folder):
        if not passes(folder, [command], None):
            raise BaselineFailure(path)

    return time.monotonic() - start


def copies(root, temporary, count):
    """
    count copies of the project in temporary, made from one more, the original, that no test runs in
    and that gives back what a run changed. The project itself may change while the gate runs (an
    edit); the original stays as the project was when the mutants were made.
    """
    shutil.copytree(root, temporary / ORIGINAL, symlinks=True, ignore=IGNORED, copy_function=fresh_copy)
    folders = [temporary / str(index) for index in range(count)]
    for folder in folders:
        shutil.copytree(temporary / ORIGINAL, folder, symlinks=True, copy_function=fresh_copy)

    return folders


def fresh_copy(source, destination):
    """
    A copy of the file source that keeps its modification time, which state() relies on, but takes
    the time of the copy as its access time. macOS removes the files of the temporary folder whose
    access and creation times are both over three days old (dirhelper, every night), and setting
    an older modification time sets the creation time back to it: with the project's times, a file
    no test reads (an empty __init__.py) left the original in the middle of a run. On Linux,
    systemd-tmpfiles goes by the newest of the times, and the change time of a copy is always new.
    """
    shutil.copy2(source, destination)
    os.utime(destination, ns=(time.time_ns(), os.stat(destination).st_mtime_ns))


def run(root, mutants, jobs, report=print):
    """[(mutant, outcome)] in the order of mutants; report gets a line for each survivor. The
    mutants run jobs at once; those that timed out run again alone after them."""
    with tempfile.TemporaryDirectory() as temporary:
        folders = copies(root, Path(temporary), jobs)
        limits = timeouts(folders[0], sorted({mutant.path for mutant in mutants}))
        results = in_parallel(folders, mutants, limits, report)
        return [again_alone(folders[0], mutant, result, limits, report) for mutant, result in results]


def in_parallel(folders, mutants, limits, report):
    """[(mutant, outcome)] of the mutants tested at once, one in each folder."""
    free = queue.Queue()
    for folder in folders:
        free.put(folder)

    def test(mutant):
        folder = free.get()
        try:
            return mutant, outcome(folder, mutant, limits[mutant.path])
        finally:
            free.put(folder)

    results = []
    with concurrent.futures.ThreadPoolExecutor(len(folders)) as pool:
        for mutant, result in pool.map(test, mutants):
            results.append((mutant, result))
            report_survivor(mutant, result, report)

    return results


def again_alone(folder, mutant, result, limits, report):
    """
    (mutant, outcome), with a mutant that timed out among the others tested again, alone. The others
    slow its tests down: on a machine with fewer free processors than jobs, past a limit measured
    alone. Then it survives or is killed like any other, and times out only if it does so again.
    """
    if result != TIMED_OUT:
        return mutant, result

    retried = outcome(folder, mutant, limits[mutant.path])
    report_survivor(mutant, retried, report)
    return mutant, retried


def report_survivor(mutant, result, report):
    if result != SURVIVED:
        return

    report(f"SURVIVED {mutant.path}:{mutant.line} {mutant.description}")


def summary(results):
    counts = collections.Counter(result for _mutant, result in results)
    each = ", ".join(f"{counts[result]} {result}" for result in (KILLED, SURVIVED, TIMED_OUT, INVALID))
    return f"Mutation: {len(results)} mutants, {each}."
