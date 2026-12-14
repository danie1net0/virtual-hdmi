"""
Which lines of which files the mutation gate mutates, and which tests run against the mutants of each
file.

The gate mutates the lines added or changed since a base revision, and no others: a changed test, or
a change to the gate's own operators, pulls in no code that did not change itself, since a whole
script takes hours. Deleted lines have no mutants either. What such changes let survive shows in the
scheduled run, which mutates everything. Each mutant of a Python source runs against the whole
Python suite.
"""

import subprocess
import sys

from tests.mutation import lines

PYTHON_SOURCES = ("virtual-monitor.py", "virtual_monitor/*.py", "tests/shell/shell_coverage.py", "tests/mutation/*.py")
PYTHON_TESTS = (sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "--failfast")
# The shell tests that run against each script; tests/test_mutation_scope.py checks that it lists
# every script and every shell test
SHELL_TESTS = {
    "get.sh": ("tests/shell/test_get.sh",),
    "install.sh": ("tests/shell/test_install.sh", "tests/shell/test_get.sh"),
    "scripts/auto-login.sh": ("tests/shell/test_auto_login.sh",),
    "scripts/install-edid.sh": ("tests/shell/test_install_edid.sh",),
    "scripts/install-session.sh": ("tests/shell/test_install_session.sh",),
    "scripts/install-xfce.sh": ("tests/shell/test_install_xfce.sh",),
    "scripts/keep-session.sh": ("tests/shell/test_keep_session.sh", "tests/shell/test_install_session.sh"),
    "scripts/set-edid.sh": ("tests/shell/test_set_edid.sh", "tests/shell/test_install_edid.sh"),
}


def python_sources(root):
    return sorted({path.relative_to(root).as_posix() for pattern in PYTHON_SOURCES for path in root.glob(pattern)})


def everything(root):
    """Every file the gate can mutate: the Python sources, then the shell scripts."""
    return [*python_sources(root), *SHELL_TESTS]


def test_commands(path):
    """The commands that run the tests against a mutant of path."""
    if path.endswith(".py"):
        return [list(PYTHON_TESTS)]

    return [["bash", test] for test in SHELL_TESTS[path]]


def git(root, *arguments):
    return subprocess.run(["git", *arguments], cwd=root, capture_output=True, text=True)


def changed_lines(root, base):
    """{file: the numbers of its lines added or changed since base} for each file the gate can mutate
    that has any; None instead of the numbers for a file git does not track, which is new as a whole.
    None alone when git does not know base."""
    if git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").returncode != 0:
        return None

    untracked = git(root, "ls-files", "--others", "--exclude-standard").stdout.splitlines()
    found = {source: lines_since(root, base, source, untracked) for source in everything(root)}
    return {source: numbers for source, numbers in found.items() if numbers != set()}


def lines_since(root, base, source, untracked):
    if source in untracked:
        return None

    # Without the colors or the external diff that the user's git configuration may set
    diff = git(root, "diff", "--no-color", "--no-ext-diff", "--unified=0", base, "--", source)
    return lines.added_lines(diff.stdout)
