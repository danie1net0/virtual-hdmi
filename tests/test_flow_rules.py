"""Keeps the control flow flat: no else, elif, conditional expressions or ifs inside ifs.

Python is checked through the AST; shell scripts line by line, since bash has no parser here.
"""

import ast
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = sorted([ROOT / "virtual-monitor.py", *ROOT.glob("virtual_monitor/*.py"), *ROOT.glob("tests/**/*.py")])
SHELL = sorted([ROOT / "get.sh", ROOT / "install.sh", *ROOT.glob("scripts/*.sh"), *ROOT.glob("tests/**/*.sh")])
SHELL_ELSE = re.compile(r"(^|[;\s])(else|elif)\b")
# Quoted text and [[ ]] tests, which hold && and || that are not commands; a command substitution
# in double quotes is code
SHELL_QUOTED = re.compile(r"'[^']*'|\"(\\.|[^\"\\])*\"|\[\[.*?\]\]")
COMMAND_SUBSTITUTION = re.compile(r"\$\((.*)\)")
# A command goes on after a line that ends in \, && or ||
SHELL_CONTINUED = re.compile(r"(\\|&&|\|\|)\s*$")
SHELL_AND_OR = re.compile(r"&&.*\|\|")
# A shell if has its then on the same line here; awk ifs inside quoted programs have none. A then
# alone on a line is refused, and so is a fi with no counted if (a then on a continuation line),
# so no if goes uncounted
SHELL_IF = re.compile(r"(^|[;\s(])if\s.*\bthen\b")
SHELL_THEN_ALONE = re.compile(r"^\s*then\b")
SHELL_FI = re.compile(r"(^|[;\s])fi\b")
SHELL_COMMENT = re.compile(r"(^|\s)#.*")


def python_problems(path):
    problems = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.IfExp):
            problems.append(f"{node.lineno}: conditional expression")

        if isinstance(node, (ast.If, ast.For, ast.While, ast.Try)) and node.orelse:
            problems.append(f"{node.lineno}: else")

        if not isinstance(node, ast.If):
            continue

        nested = [child for statement in node.body for child in ast.walk(statement) if isinstance(child, ast.If)]
        problems.extend(f"{child.lineno}: if inside the if of line {node.lineno}" for child in nested)

    return problems


def shell_code(line):
    """The line without quoted text, [[ ]] tests and the comment."""
    return SHELL_COMMENT.sub("", without_quoted_text(line))


def without_quoted_text(line):
    return SHELL_QUOTED.sub(substituted_code, line)


def substituted_code(match):
    """What stays of quoted text: the code of a command substitution in double quotes."""
    found = COMMAND_SUBSTITUTION.search(match.group(0))
    if found is None or not match.group(0).startswith('"'):
        return ""

    return f" {without_quoted_text(found.group(1))} "


def logical_lines(text):
    """(number of the first line, code) of each command, with the lines it goes on over joined
    before the quoted text goes: a [[ ]] test may span them."""
    joined = []
    for number, line in enumerate(text.splitlines(), 1):
        if joined and SHELL_CONTINUED.search(shell_code(joined[-1][1])):
            joined[-1] = (joined[-1][0], f"{joined[-1][1].rstrip().rstrip(chr(92))} {line}")
            continue

        joined.append((number, line))

    return [(number, shell_code(line)) for number, line in joined]


def shell_problems(path):
    problems = []
    depth = 0
    for number, code in logical_lines(path.read_text()):
        if SHELL_ELSE.search(code):
            problems.append(f"{number}: else/elif")

        if SHELL_AND_OR.search(code):
            problems.append(f"{number}: && then || as an if/else")

        if SHELL_THEN_ALONE.match(code):
            problems.append(f"{number}: then on its own line")

        for _match in SHELL_IF.finditer(code):
            depth += 1
            if depth > 1:
                problems.append(f"{number}: if inside an if")

        depth -= len(SHELL_FI.findall(code))
        if depth < 0:
            problems.append(f"{number}: fi of an if whose then is on another line")
            depth = 0

    return problems


class FlowRulesTest(unittest.TestCase):
    def test_python_has_flat_control_flow(self):
        for path in PYTHON:
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertEqual(python_problems(path), [])

    def test_shell_has_flat_control_flow(self):
        for path in SHELL:
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertEqual(shell_problems(path), [])

    def test_detects_each_problem(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        sample = Path(temporary.name) / "sample"

        sample.write_text("a = 1 if b else 2\nif a:\n    if b:\n        pass\nelse:\n    pass\n")
        problems = sorted(python_problems(sample))

        self.assertEqual(problems, ["1: conditional expression", "2: else", "3: if inside the if of line 2"])

        sample.write_text('if x; then :; else :; fi\nelif y\n# else in a comment\necho "elsewhere"\n')
        self.assertEqual(shell_problems(sample), ["1: else/elif", "2: else/elif"])

        sample.write_text(
            'test -f a && echo yes || echo no\n'
            '[[ -f a && -f b ]] || exit 1\n'
            'echo "a && b || c"\n'
            'if a; then\n'
            '    if b; then :; fi\n'
            'fi\n'
            'if c; then :; fi\n'
            "awk '{ if (x) { print } }'\n"
            'if d\n'
            '  then :\n'
            'fi\n'
        )
        self.assertEqual(
            shell_problems(sample),
            [
                "1: && then || as an if/else",
                "5: if inside an if",
                "10: then on its own line",
                "11: fi of an if whose then is on another line",
            ],
        )

        sample.write_text(
            'if [[ -f a ]] \\\n'
            '    && [[ -f b ]]; then\n'
            'fi\n'
            'if x; then\n'
            '    if y; then :; fi\n'
            'fi\n'
        )
        self.assertEqual(shell_problems(sample), ["5: if inside an if"])

        sample.write_text(
            'x="$(if a; then echo 1; fi)"\n'
            'if b; then\n'
            '    y="$(if c; then echo 2; fi)"\n'
            'fi\n'
            'state="$([[ -f a ]] && echo on || echo off)"\n'
            'run && x \\\n'
            '    || y\n'
            'run &&\n'
            '    other || last\n'
            'name="$(basename "$0")"\n'
            "echo 'if a; then $(b)' \"$HOME\"\n"
        )
        self.assertEqual(
            shell_problems(sample),
            [
                "3: if inside an if",
                "5: && then || as an if/else",
                "6: && then || as an if/else",
                "8: && then || as an if/else",
            ],
        )


if __name__ == "__main__":
    unittest.main()
