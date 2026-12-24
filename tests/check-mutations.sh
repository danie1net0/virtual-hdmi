#!/usr/bin/env bash
# Mutation gate: no mutant may survive in the lines changed since the base revision.
#
#   bash tests/check-mutations.sh [FILE ...]
#
# MUTATION_BASE is the base revision (default: origin/master). A FILE given is mutated whole, and
# every file when git does not know the base or with MUTATION_SCOPE=all; a changed test pulls in no
# code (see tests/mutation/scope.py). MUTATION_SHARD=0/4 to 3/4 tests one of four slices of the
# mutants, and MUTATION_JOBS how many at once (default: two, or fewer when the gate may use fewer
# processors, the fewest of its CPU affinity and its cgroup's CPU quota: one per processor would
# take the whole machine). A mutant that timed out among the others runs again alone, and counts as
# timed out only if it does so again. Needs Python 3.12 or later: before it, the code inside
# f-strings has wrong positions. It refuses to run as root, and in the PATH of the tests sudo, doas
# and pkexec refuse to run anything: a mutant could run a system script on the real system. Each
# process of the tests may take 2 GB of data memory (ulimit -d): a mutant can make a test allocate
# without end. A shell test file stops at its first failure (STOP_AT_FIRST_FAILURE in
# tests/shell/lib.sh).

set -euo pipefail
CDPATH= cd -- "$(dirname "$0")/.." > /dev/null

exec python3 -m tests.mutation "$@"
