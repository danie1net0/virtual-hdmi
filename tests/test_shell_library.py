"""Tests of record in tests/shell/lib.sh, which counts a failure of a shell test and can stop the
file at the first one. Every shell test file exercises the other helpers."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIBRARY = ROOT / "tests" / "shell" / "lib.sh"
# A test file whose first two checks fail
TWO_FAILURES = 'source "$1"\nrecord "first" 0\nrecord "second" 0\nrecord "third" 1\necho "reached the end"\n'
# The variables that change what lib.sh does
SETTINGS = ("STOP_AT_FIRST_FAILURE", "COVERAGE")


def run_test_file(text, **variables):
    """(status, output lines) of a shell test file with this text, run with variables set and
    with none of the settings the test run itself has."""
    environment = {name: value for name, value in os.environ.items() if name not in SETTINGS}
    with tempfile.TemporaryDirectory() as folder:
        test_file = Path(folder) / "test_sample.sh"
        test_file.write_text(text)
        run = subprocess.run(
            ["bash", test_file, LIBRARY], env={**environment, **variables}, capture_output=True, text=True, check=False
        )

    return run.returncode, run.stdout.splitlines()


class RecordTest(unittest.TestCase):
    def test_a_failure_is_counted_and_the_file_goes_on(self):
        self.assertEqual(
            run_test_file(TWO_FAILURES + 'echo "$FAILURES of $TOTAL failed"\n'),
            (0, ["FAIL  first", "FAIL  second", "ok    third", "reached the end", "2 of 3 failed"]),
        )

    def test_stop_at_first_failure_ends_the_file_there_with_status_1(self):
        self.assertEqual(run_test_file(TWO_FAILURES, STOP_AT_FIRST_FAILURE="1"), (1, ["FAIL  first"]))

    def test_only_1_stops_at_the_first_failure(self):
        status, lines = run_test_file(TWO_FAILURES, STOP_AT_FIRST_FAILURE="0")
        self.assertEqual((status, lines[-1]), (0, "reached the end"))

    def test_a_file_with_no_failure_runs_to_the_end_either_way(self):
        passing = 'source "$1"\nrecord "first" 1\necho "reached the end"\n'
        self.assertEqual(run_test_file(passing, STOP_AT_FIRST_FAILURE="1"), (0, ["ok    first", "reached the end"]))


if __name__ == "__main__":
    unittest.main()
