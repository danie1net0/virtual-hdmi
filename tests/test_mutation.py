"""Tests of tests/mutation/__init__.py: a mutant and the list of the distinct ones."""

import dataclasses
import unittest

from tests.mutation import Mutant, distinct

FIRST = Mutant("a.py", 1, "first", "x = 2\n")
SECOND = Mutant("a.py", 1, "second", "x = 3\n")


class DistinctTest(unittest.TestCase):
    def test_keeps_the_first_of_each_text_and_drops_the_original(self):
        same = Mutant("a.py", 2, "same", "x = 2\n")
        original = Mutant("a.py", 3, "original", "x = 1\n")
        self.assertEqual(distinct([FIRST, same, original, SECOND], "x = 1\n"), [FIRST, SECOND])

    def test_a_mutant_does_not_change(self):
        with self.assertRaises(dataclasses.FrozenInstanceError):
            FIRST.line = 2


if __name__ == "__main__":
    unittest.main()
