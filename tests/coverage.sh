#!/usr/bin/env bash
# Measures coverage: Python with coverage.py (lines and branches; .coveragerc requires 100%, and a
# source that no test imports counts as 0%) and shell scripts through xtrace (lines; needs bash 4.1+
# and a regular user).
#
#   bash tests/coverage.sh
#
# On macOS, bash 3.2 cannot split the xtrace; run it in a container, for example:
#   docker run --rm -v "$PWD":/project:ro -w /project --user 1000:1000 -e HOME=/tmp python:3.13-slim \
#       bash -c 'pip -q install --user coverage && bash tests/coverage.sh'

set -uo pipefail
CDPATH= cd -- "$(dirname "$0")/.." > /dev/null || exit 1

failures=0
DATA="$(mktemp -d)"
trap 'rm -rf "$DATA"' EXIT

python_coverage() {
    if ! python3 -c 'import coverage' 2> /dev/null; then
        echo "coverage.py not installed (pip install coverage); skipping."
        failures=$((failures + 1))
        return
    fi

    if ! python3 -m coverage run --data-file="$DATA/python" -m unittest discover -s tests -t . 2> "$DATA/unittest"; then
        cat "$DATA/unittest"
        failures=$((failures + 1))
    fi

    python3 -m coverage report --data-file="$DATA/python" || failures=$((failures + 1))
}

shell_coverage() {
    if [[ ${BASH_VERSINFO[0]} -lt 4 || ( ${BASH_VERSINFO[0]} -eq 4 && ${BASH_VERSINFO[1]} -lt 1 ) || "$(id -u)" -eq 0 ]]; then
        echo "Needs bash 4.1+ and a regular user (bash ignores PS4 from the environment as root); see the header."
        failures=$((failures + 1))
        return
    fi

    export COVERAGE="$DATA/shell"
    : > "$COVERAGE"
    for test in tests/shell/test_*.sh; do
        bash "$test" > /dev/null || { echo "Failed: $test"; failures=$((failures + 1)); }
    done

    python3 tests/shell/shell_coverage.py "$COVERAGE" get.sh install.sh scripts/*.sh || failures=$((failures + 1))
}

echo "== Python"
python_coverage

echo "== Shell"
shell_coverage

exit $((failures > 0))
