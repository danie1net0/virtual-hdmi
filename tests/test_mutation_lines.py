"""Tests of tests/mutation/lines.py, which finds the lines of a diff and of a mutant."""

import unittest

from tests.mutation import lines


class AddedLinesTest(unittest.TestCase):
    def test_a_hunk_gives_the_lines_of_the_new_file(self):
        self.assertEqual(lines.added_lines("@@ -2,1 +5,3 @@ def name():\n-a\n+b\n+c\n+d\n"), {5, 6, 7})

    def test_a_hunk_without_a_count_is_one_line(self):
        self.assertEqual(lines.added_lines("@@ -2 +4 @@\n-a\n+b\n"), {4})

    def test_a_hunk_that_only_deletes_has_none(self):
        self.assertEqual(lines.added_lines("@@ -2,2 +1,0 @@\n-a\n-b\n"), set())

    def test_every_hunk_counts(self):
        self.assertEqual(lines.added_lines("--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n@@ -8,0 +9,2 @@\n+c\n+d\n"), {1, 9, 10})

    def test_a_hunk_header_inside_the_file_is_no_hunk(self):
        self.assertEqual(lines.added_lines("@@ -1 +1 @@\n-a\n+@@ -1 +30 @@\n"), {1})

    def test_no_diff_has_none(self):
        self.assertEqual(lines.added_lines(""), set())


class ReplacedLinesTest(unittest.TestCase):
    def test_one_changed_line(self):
        self.assertEqual(lines.replaced_lines("a\nb\nc", "a\nX\nc"), range(2, 3))

    def test_the_first_and_the_last_line(self):
        self.assertEqual(lines.replaced_lines("a\nb", "X\nb"), range(1, 2))
        self.assertEqual(lines.replaced_lines("a\nb", "a\nX"), range(2, 3))

    def test_from_the_first_to_the_last_difference(self):
        self.assertEqual(lines.replaced_lines("a\nb\nc\nd\ne", "a\nX\nc\nX\ne"), range(2, 5))

    def test_several_lines_written_as_one(self):
        self.assertEqual(lines.replaced_lines("a\nb\nc\nd", "a\nX\nd"), range(2, 4))

    def test_a_deleted_line(self):
        self.assertEqual(lines.replaced_lines("a\nb\nc", "a\nc"), range(2, 3))

    def test_a_deleted_line_equal_to_the_next_one_is_one_line(self):
        self.assertEqual(lines.replaced_lines("a\nb\nb\nc", "a\nb\nc"), range(3, 4))


class CommonLengthTest(unittest.TestCase):
    def test_counts_up_to_the_first_difference(self):
        self.assertEqual(lines.common_length("abcd", "abxd"), 2)

    def test_stops_at_the_end_of_the_shortest(self):
        self.assertEqual(lines.common_length("ab", "abc"), 2)

    def test_nothing_in_common(self):
        self.assertEqual(lines.common_length("a", "b"), 0)
