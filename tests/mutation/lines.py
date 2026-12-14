"""
Line numbers of changes: the lines a git diff adds to a file, and those a mutant replaces in it. The
gate keeps the mutants that replace an added line.
"""

import itertools
import operator
import re

# The header of a hunk, whose second part tells the lines of the new file: +START,COUNT, or +START
# for one line. A line of the file comes after +, - or a space, so it never starts with @@
HUNK = re.compile(r"^@@ -\S+ \+(?P<start>\d+)(,(?P<count>\d+))? @@", re.MULTILINE)


def added_lines(diff):
    """The line numbers of the new file that the diff of one file, made with --unified=0, adds or
    changes. A hunk that only deletes has none."""
    return {line for hunk in HUNK.finditer(diff) for line in hunk_lines(hunk)}


def hunk_lines(hunk):
    start = int(hunk["start"])
    return range(start, start + int(hunk["count"] or "1"))


def replaced_lines(original, mutated):
    """The line numbers of the original text from the first to the last line that differs in the
    mutated one."""
    before = original.split("\n")
    after = mutated.split("\n")
    start = common_length(before, after)
    # Without the common start, or a deleted line equal to the next one would count in both ends
    end = common_length(reversed(before[start:]), reversed(after[start:]))
    return range(start + 1, len(before) - end + 1)


def common_length(first, second):
    """How many items the two have in common from the start on."""
    return len(list(itertools.takewhile(bool, map(operator.eq, first, second))))
