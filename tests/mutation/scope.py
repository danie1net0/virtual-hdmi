"""
Which files the mutation gate mutates, and which tests run against the mutants of each one.

The gate mutates the files that changed since a base revision. A changed test pulls in the code it
tests: a Python test the Python sources it imports or names (tests/snapshots counts as
tests/test_interface_texts.py, and a deleted test or another Python helper in tests/ pulls in every
Python source); a shell test or its snapshot pulls in the scripts it tests; tests/shell/lib.sh pulls
in every script. Each mutant of a Python source still runs against the whole Python suite: which
sources a test pulls in only keeps a pipeline from mutating them all for every test it changes.

The gate's own files are mutated themselves, with two more: a change to SHELL_TESTS in this file
pulls in each script whose list of tests changed, and a change to python_mutants.py every Python
source. A change to shell_mutants.py, runner.py or shell_coverage.py pulls in no script, since
mutating them all takes hours; the scheduled run that mutates everything covers it.
"""

import ast
import itertools
import re
import subprocess
import sys
from pathlib import PurePosixPath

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
SHELL_LIBRARY = "tests/shell/lib.sh"
SCOPE = "tests/mutation/scope.py"
PYTHON_MUTANTS = "tests/mutation/python_mutants.py"
PYTHON_TEST = re.compile(r"tests/test_\w+\.py")
PYTHON_HELPER = re.compile(r"tests/[^/]+\.py")
SNAPSHOT = re.compile(r"tests/snapshots/.+")
SNAPSHOT_TEST = "tests/test_interface_texts.py"
SHELL_TEST = re.compile(r"tests/shell/(snapshots/)?(?P<name>test_\w+)\.(sh|txt)")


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


def changed_files(root, base):
    """The files changed since base, untracked and deleted ones included: deleting a test can let
    mutants of the code it tested survive. The scripts whose tests changed in SHELL_TESTS come
    too, as if changed. None when git does not know base."""
    if git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").returncode != 0:
        return None

    changed = git(root, "diff", "--name-only", base).stdout.splitlines()
    untracked = git(root, "ls-files", "--others", "--exclude-standard").stdout.splitlines()
    files = [*changed, *untracked]
    return [*files, *retested_scripts(root, base, files)]


def retested_scripts(root, base, files):
    """The scripts whose entry in SHELL_TESTS is new or lists other tests than at base, when this
    file is among files: the mutants only a dropped test killed would otherwise never run."""
    if SCOPE not in files:
        return []

    listed = shell_tests_at(root, base)
    return [script for script, tests in SHELL_TESTS.items() if listed.get(script) != tests]


def shell_tests_at(root, base):
    """SHELL_TESTS as this file had it at base, read without running the file; empty when base has
    no such file or no SHELL_TESTS in it. Where base has no such file, git show prints nothing on
    its standard output, which holds no statement."""
    shown = git(root, "show", f"{base}:{SCOPE}")
    for statement in ast.parse(shown.stdout).body:
        if isinstance(statement, ast.Assign) and ast.unparse(statement.targets[0]) == "SHELL_TESTS":
            return ast.literal_eval(statement.value)

    return {}


def shell_test(path):
    """The shell test of path, when path is one or its snapshot; None otherwise."""
    found = SHELL_TEST.fullmatch(path)
    if found is None:
        return None

    return f"tests/shell/{found['name']}.sh"


def dotted_prefixes(name):
    """a.b.c, and the packages a and a.b that importing it imports too."""
    return set(itertools.accumulate(name.split("."), lambda package, part: f"{package}.{part}"))


def named_by(node):
    """The modules and files a node of a test names: what it imports, with the packages around it,
    and its constants, among them the strings through which runpy runs a module or a file (only a
    string can equal a name)."""
    if isinstance(node, ast.Import):
        return {prefix for alias in node.names for prefix in dotted_prefixes(alias.name)}

    if isinstance(node, ast.ImportFrom):
        # A relative import has no module; the tests import by absolute names
        module = str(node.module)
        return dotted_prefixes(module) | {f"{module}.{alias.name}" for alias in node.names}

    if isinstance(node, ast.Constant):
        return {node.value}

    return set()


def source_names(source):
    """What a test names to reach source: its module, its file name, and for __init__.py and
    __main__.py its package (runpy runs a package's __main__.py)."""
    path = PurePosixPath(source)
    names = {".".join(path.with_suffix("").parts), path.name}
    if path.stem in ("__init__", "__main__"):
        names.add(".".join(path.parent.parts))

    return names


def tested_sources(root, test, sources):
    """The Python sources test names, or all of them when test is gone, since what it tested is not
    known."""
    python = [source for source in sources if source.endswith(".py")]
    try:
        tree = ast.parse((root / test).read_text())
    except FileNotFoundError:
        return python

    named = {name for node in ast.walk(tree) for name in named_by(node)}
    return [source for source in python if source_names(source) & named]


def affected_by(root, path, sources):
    if SNAPSHOT.fullmatch(path):
        return tested_sources(root, SNAPSHOT_TEST, sources)

    if PYTHON_TEST.fullmatch(path):
        return tested_sources(root, path, sources)

    # New mutation operators give every Python source new mutants, and a helper may serve any test
    if path == PYTHON_MUTANTS or PYTHON_HELPER.fullmatch(path):
        return [source for source in sources if source.endswith(".py")]

    if path in sources:
        return [path]

    if path == SHELL_LIBRARY:
        return list(SHELL_TESTS)

    test = shell_test(path)
    if test is None:
        return []

    scripts = [script for script, tests in SHELL_TESTS.items() if test in tests]
    if scripts:
        return scripts

    # A deleted shell test is in no list any more, so which scripts it tested is not known
    return list(SHELL_TESTS)


def affected(root, changed):
    """The files to mutate for the changed files, in the order of everything()."""
    sources = everything(root)
    found = {source for path in changed for source in affected_by(root, path, sources)}
    return [source for source in sources if source in found]
