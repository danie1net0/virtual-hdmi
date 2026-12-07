"""
The mutation gate: no mutant may survive in the files that changed since the base revision.

Run it through tests/check-mutations.sh, or as python3 -m tests.mutation. The options default to
environment variables, so CI and tests/run.sh set them the same way: MUTATION_BASE (the base
revision, origin/master by default), MUTATION_SCOPE=all (every file), MUTATION_SHARD (one slice of
the mutants, 0/4 to 3/4 for four slices) and MUTATION_JOBS (mutants tested at once, by default
MAXIMUM_DEFAULT_JOBS or fewer: see default_jobs).
"""

import argparse
import os
import re
import sys
from pathlib import Path

from tests.mutation import python_mutants, runner, scope, shell_mutants

ROOT = Path(__file__).resolve().parent.parent.parent
GENERATORS = {".py": python_mutants.mutants, ".sh": shell_mutants.mutants}
SHARD = re.compile(r"(?P<index>\d+)/(?P<total>\d+)")
# The CPU quota of the process's cgroup (v2): microseconds it may run in each period, or max
CPU_QUOTA = Path("/sys/fs/cgroup/cpu.max")
# Mutants tested at once without MUTATION_JOBS. Each one runs the whole suite in its own copy of the
# project: one per processor takes the whole machine, and with other sessions or builds running it
# runs out of processors and memory. Two, as the mutation runs of the other projects here.
MAXIMUM_DEFAULT_JOBS = 2


def shard(text):
    """(index, total) for "index/total", with 0 <= index < total."""
    found = SHARD.fullmatch(text)
    if found is None or int(found["index"]) >= int(found["total"]):
        raise argparse.ArgumentTypeError(f"{text} is not a slice like 0/4 (index from 0, below the total)")

    return int(found["index"]), int(found["total"])


def usable_processors(quota_file=CPU_QUOTA, operating_system=os):
    """
    The processors the gate may keep busy, at least one. os.cpu_count() counts every processor of
    the machine, also in a container that may use two of them: there, sixteen jobs would share two
    processors and push the tests of a mutant past their limit. The fewest of the processors, those
    the process may run on (its affinity) and those of its cgroup's CPU quota.
    """
    limits = [operating_system.cpu_count(), *affinity(operating_system), *quota(quota_file)]
    return max(1, min(limits))


def default_jobs(quota_file=CPU_QUOTA, operating_system=os):
    """The mutants tested at once without MUTATION_JOBS: MAXIMUM_DEFAULT_JOBS, or fewer when the gate
    may use fewer processors (usable_processors)."""
    return min(MAXIMUM_DEFAULT_JOBS, usable_processors(quota_file, operating_system))


def affinity(operating_system):
    """[the processors the process may run on] where the system tells (Linux); [] elsewhere (macOS)."""
    if not hasattr(operating_system, "sched_getaffinity"):
        return []

    return [len(operating_system.sched_getaffinity(0))]


def quota(path):
    """[the processors of the CPU quota in path, as "200000 100000" for two]; [] with no quota ("max
    100000") or no file (cgroup v1, macOS)."""
    try:
        limit, period = path.read_text().split()
    except OSError:
        return []

    if limit == "max":
        return []

    return [int(limit) // int(period)]


def parser():
    argument_parser = argparse.ArgumentParser(prog="tests/check-mutations.sh", description=__doc__.strip().splitlines()[0])
    argument_parser.add_argument("files", nargs="*", help="files to mutate instead of the changed ones")
    argument_parser.add_argument("--base", default=os.environ.get("MUTATION_BASE", "origin/master"), help="base revision")
    argument_parser.add_argument(
        "--all", action="store_true", default=os.environ.get("MUTATION_SCOPE") == "all", help="mutate every file"
    )
    argument_parser.add_argument(
        "--shard", type=shard, default=os.environ.get("MUTATION_SHARD", "0/1"), help="slice of the mutants, like 0/4"
    )
    argument_parser.add_argument(
        "--jobs", type=int, default=int(os.environ.get("MUTATION_JOBS", default_jobs())), help="mutants at once"
    )
    return argument_parser


def say(line):
    # CI shows the output as it comes only when each line is flushed
    print(line, flush=True)


def files_to_mutate(options, root):
    if options.files:
        return options.files

    if options.all:
        return scope.everything(root)

    changed = scope.changed_files(root, options.base)
    if changed is None:
        say(f"Mutation: {options.base} is not a known revision, so every file is mutated.")
        return scope.everything(root)

    return scope.affected(root, changed)


def mutants_of(root, files, slice_of_mutants):
    index, total = slice_of_mutants
    found = [mutant for path in files for mutant in GENERATORS[Path(path).suffix](root, path)]
    return found[index::total]


def supported(version):
    """Before Python 3.12, the code inside an f-string has wrong positions: its mutants would land in
    the wrong place, or not parse."""
    return (version.major, version.minor) >= (3, 12)


def main(arguments, root=ROOT):
    if not supported(sys.version_info):
        say("The mutation gate needs Python 3.12 or later.")
        return 2

    # As root, a mutant that misses a ROOT= of the tests, or elevate() that runs a script with no
    # sudo, would change the real system
    if os.geteuid() == 0:
        say("Run the mutation gate as a regular user, not as root.")
        return 2

    options = parser().parse_args(arguments)
    files = files_to_mutate(options, root)
    if not files:
        say(f"Mutation: nothing to mutate since {options.base}.")
        return 0

    mutants = mutants_of(root, files, options.shard)
    say(f"Mutation of {', '.join(files)}: {len(mutants)} mutants.")
    try:
        results = runner.run(root, mutants, options.jobs, report=say)
    except runner.BaselineFailure as failure:
        say(f"The tests of {failure} fail without any mutant, so no mutant was tested.")
        return 1
    except runner.MissingOriginal as missing:
        say(f"{missing} is gone, so the copies of the project can no longer be put back: something removed it while the gate ran.")
        return 1

    say(runner.summary(results))
    if any(result == runner.SURVIVED for _mutant, result in results):
        say("Mutants survived. Add a test that fails on each one, or rewrite the code.")
        return 1

    return 0
