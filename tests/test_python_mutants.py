"""Tests of tests/mutation/python_mutants.py, which finds the mutants of a Python file."""

import tempfile
import unittest
from pathlib import Path

from tests.mutation import Mutant, python_mutants


def mutate(source):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "sample.py").write_text(source)
        return python_mutants.mutants(root, "sample.py")


def changes(source):
    return [(mutant.line, mutant.description, mutant.text) for mutant in mutate(source)]


def described(source, description):
    return [mutant.text for mutant in mutate(source) if mutant.description == description]


class ComparisonTest(unittest.TestCase):
    def test_each_operator_swaps_with_its_opposite(self):
        swaps = (
            ("==", "!=", "Eq -> NotEq"),
            ("!=", "==", "NotEq -> Eq"),
            ("<", "<=", "Lt -> LtE"),
            ("<=", "<", "LtE -> Lt"),
            (">", ">=", "Gt -> GtE"),
            (">=", ">", "GtE -> Gt"),
            ("is", "is not", "Is -> IsNot"),
            ("is not", "is", "IsNot -> Is"),
            ("in", "not in", "In -> NotIn"),
            ("not in", "in", "NotIn -> In"),
        )
        for old, new, description in swaps:
            with self.subTest(old=old):
                self.assertEqual(described(f"x = a {old} b\n", description), [f"x = (a {new} b)\n"])

    def test_a_chain_swaps_one_operator_at_a_time(self):
        self.assertEqual(
            changes("x = a < b < c\n"),
            [
                (1, "delete statement", "pass\n"),
                (1, "Lt -> LtE", "x = (a <= b < c)\n"),
                (1, "Lt -> LtE", "x = (a < b <= c)\n"),
            ],
        )


class BooleanTest(unittest.TestCase):
    def test_swaps_and_or_and_drops_each_operand(self):
        self.assertEqual(
            changes("x = a and b or c\n"),
            [
                (1, "delete statement", "pass\n"),
                (1, "Or -> And", "x = ((a and b) and c)\n"),
                (1, "drop operand 1", "x = (c)\n"),
                (1, "drop operand 2", "x = (a and b)\n"),
                (1, "And -> Or", "x = (a or b) or c\n"),
                (1, "drop operand 1", "x = (b) or c\n"),
                (1, "drop operand 2", "x = (a) or c\n"),
            ],
        )

    def test_drops_not(self):
        self.assertEqual(changes("x = not a\n"), [(1, "delete statement", "pass\n"), (1, "drop not", "x = (a)\n")])

    def test_keeps_the_other_unary_operators(self):
        self.assertEqual(changes("x = -a\n"), [(1, "delete statement", "pass\n")])


class OperatorTest(unittest.TestCase):
    def test_each_operator_swaps(self):
        swaps = (
            ("+", "-", "Add -> Sub"),
            ("-", "+", "Sub -> Add"),
            ("*", "/", "Mult -> Div"),
            ("/", "*", "Div -> Mult"),
            ("//", "/", "FloorDiv -> Div"),
            ("%", "//", "Mod -> FloorDiv"),
            ("|", "&", "BitOr -> BitAnd"),
            ("&", "|", "BitAnd -> BitOr"),
            ("<<", ">>", "LShift -> RShift"),
            (">>", "<<", "RShift -> LShift"),
        )
        for old, new, description in swaps:
            with self.subTest(old=old):
                self.assertEqual(
                    changes(f"x = a {old} b\n"), [(1, "delete statement", "pass\n"), (1, description, f"x = (a {new} b)\n")]
                )

    def test_keeps_the_operators_without_a_swap(self):
        self.assertEqual(changes("x = a ** b\n"), [(1, "delete statement", "pass\n")])
        self.assertEqual(changes("x **= b\n"), [(1, "delete statement", "pass\n")])
        self.assertEqual(changes("x = a @ b\n"), [(1, "delete statement", "pass\n")])

    def test_each_augmented_assignment_swaps_its_operator(self):
        swaps = (
            ("+=", "-=", "Add -> Sub"),
            ("-=", "+=", "Sub -> Add"),
            ("*=", "/=", "Mult -> Div"),
            ("/=", "*=", "Div -> Mult"),
            ("//=", "/=", "FloorDiv -> Div"),
            ("%=", "//=", "Mod -> FloorDiv"),
            ("|=", "&=", "BitOr -> BitAnd"),
            ("&=", "|=", "BitAnd -> BitOr"),
            ("<<=", ">>=", "LShift -> RShift"),
            (">>=", "<<=", "RShift -> LShift"),
        )
        for old, new, description in swaps:
            with self.subTest(old=old):
                self.assertEqual(
                    changes(f"x {old} b\n"), [(1, description, f"x {new} b\n"), (1, "delete statement", "pass\n")]
                )

    def test_an_augmented_assignment_keeps_its_target_and_value(self):
        # A statement takes no parentheses; the line after it stays as it is
        self.assertEqual(
            changes("pending.remaining -= 1  # one less\ncall()\n"),
            [
                (1, "Sub -> Add", "pending.remaining += 1  # one less\ncall()\n"),
                (1, "delete statement", "pass  # one less\ncall()\n"),
                (2, "delete statement", "pending.remaining -= 1  # one less\npass\n"),
                (1, "1 -> 2", "pending.remaining -= 2  # one less\ncall()\n"),
            ],
        )

    def test_an_augmented_assignment_over_several_lines_is_written_on_one(self):
        self.assertEqual(described("total += (\n    a\n)\n", "Add -> Sub"), ["total -= a\n"])


class ConstantTest(unittest.TestCase):
    def test_changes_each_kind_of_constant(self):
        self.assertEqual(described("x = True\n", "True -> False"), ["x = False\n"])
        self.assertEqual(described("x = False\n", "False -> True"), ["x = True\n"])
        self.assertEqual(described("x = 1\n", "1 -> 2"), ["x = 2\n"])
        self.assertEqual(described("x = 1.5\n", "1.5 -> 2.5"), ["x = 2.5\n"])
        self.assertEqual(described("x = 'text'\n", "'text' -> 'XXtextXX'"), ["x = 'XXtextXX'\n"])
        self.assertEqual(described("x = ''\n", "'' -> 'XXXX'"), ["x = 'XXXX'\n"])

    def test_changes_bytes_into_a_valid_literal(self):
        self.assertEqual(described("x = b'data'\n", "b'data' -> b'XXdataXX'"), ["x = b'XXdataXX'\n"])
        # An empty one gets bytes, and one that is no text keeps its escapes
        self.assertEqual(described("x = b''\n", "b'' -> b'XXXX'"), ["x = b'XXXX'\n"])
        self.assertEqual(described('x = b"\\x00\\xff\\n"\n', "b'\\x00\\xff\\n' -> b'XX\\x00\\xff\\nXX'"), ["x = b'XX\\x00\\xff\\nXX'\n"])

    def test_keeps_the_other_constants(self):
        self.assertEqual(changes("x = None\ny = ...\n"), [(1, "delete statement", "pass\ny = ...\n"), (2, "delete statement", "x = None\npass\n")])

    def test_shortens_long_descriptions(self):
        self.assertEqual(
            [mutant.description for mutant in mutate("x = 'a very long string that goes past thirty characters'\n")],
            ["delete statement", "'a very long string that goes  -> 'XXa very long string that goe"],
        )

    def test_counts_columns_in_bytes(self):
        self.assertEqual(
            changes('x = 1\ny = "ção" == z\n'),
            [
                (1, "delete statement", 'pass\ny = "ção" == z\n'),
                (2, "delete statement", "x = 1\npass\n"),
                (1, "1 -> 2", 'x = 2\ny = "ção" == z\n'),
                (2, "Eq -> NotEq", "x = 1\ny = ('ção' != z)\n"),
                (2, "'ção' -> 'XXçãoXX'", "x = 1\ny = 'XXçãoXX' == z\n"),
            ],
        )

    def test_replaces_nodes_over_several_lines(self):
        self.assertEqual(changes("x = (\n    1\n)\n"), [(1, "delete statement", "pass\n"), (2, "1 -> 2", "x = (\n    2\n)\n")])

    def test_changes_each_literal_part_of_an_f_string_and_its_values(self):
        self.assertEqual(
            changes('x = f"a{1}b"\n'),
            [
                (1, "delete statement", "pass\n"),
                (1, "'a' -> 'XXaXX'", "x = f'XXaXX{1}b'\n"),
                (1, "'b' -> 'XXbXX'", "x = f'a{1}XXbXX'\n"),
                (1, "1 -> 2", 'x = f"a{2}b"\n'),
            ],
        )

    def test_changes_the_plain_parts_joined_to_an_f_string(self):
        # The parser joins "Name=a\n" to the text before {y}: one part, one mutant
        source = 'x = (\n    "Name=a\\n"\n    f"Exec={y}\\n"\n    "Type=b\\n"\n)\n'
        self.assertEqual(
            changes(source),
            [
                (1, "delete statement", "pass\n"),
                (2, "'Name=a\\nExec=' -> 'XXName=a\\nExec=XX'", "x = (\n    f'XXName=a\\nExec=XX{y}\\nType=b\\n'\n)\n"),
                (2, "'\\nType=b\\n' -> 'XX\\nType=b\\nXX'", "x = (\n    f'Name=a\\nExec={y}XX\\nType=b\\nXX'\n)\n"),
            ],
        )

    def test_keeps_the_format_specs_of_f_strings(self):
        self.assertEqual(
            changes('x = f"{y:.2f}"\n'),
            [(1, "delete statement", "pass\n")],
        )


class DocstringTest(unittest.TestCase):
    def test_keeps_the_docstrings(self):
        source = '"""Module."""\n\n\nclass Sample:\n    """Class."""\n\n\ndef first():\n    """Function."""\n\n\nasync def second():\n    """Coroutine."""\n'
        self.assertEqual(changes(source), [])

    def test_changes_strings_that_are_not_docstrings(self):
        self.assertEqual(
            changes('x = 1\n"note"\n'),
            [
                (1, "delete statement", 'pass\n"note"\n'),
                (2, "delete statement", "x = 1\npass\n"),
                (1, "1 -> 2", 'x = 2\n"note"\n'),
                (2, "'note' -> 'XXnoteXX'", "x = 1\n'XXnoteXX'\n"),
            ],
        )
        self.assertEqual(
            changes('if a:\n    "note"\n'),
            [
                (1, "negate if", 'if (not (a)):\n    "note"\n'),
                (1, "delete statement", "pass\n"),
                (2, "delete statement", "if a:\n    pass\n"),
                (2, "'note' -> 'XXnoteXX'", "if a:\n    'XXnoteXX'\n"),
            ],
        )

    def test_a_first_expression_that_is_not_a_string_is_no_docstring(self):
        self.assertEqual(
            changes("def first():\n    1\n"), [(2, "delete statement", "def first():\n    pass\n"), (2, "1 -> 2", "def first():\n    2\n")]
        )
        self.assertEqual(changes("def first():\n    call()\n"), [(2, "delete statement", "def first():\n    pass\n")])


class StatementTest(unittest.TestCase):
    def test_keeps_definitions_and_imports(self):
        self.assertEqual(changes("import os\nfrom os import path\n\n\nclass Sample:\n    pass\n"), [])

    def test_negates_ifs_and_deletes_their_blocks(self):
        self.assertEqual(
            changes("if a:\n    call()\n"),
            [
                (1, "negate if", "if (not (a)):\n    call()\n"),
                (1, "delete statement", "pass\n"),
                (2, "delete statement", "if a:\n    pass\n"),
            ],
        )

    def test_negates_the_condition_of_a_while_and_of_an_assert(self):
        self.assertEqual(described("while a:\n    call()\n", "negate while"), ["while (not (a)):\n    call()\n"])
        self.assertEqual(described("assert a < b, 'a'\n", "negate assert"), ["assert (not (a < b)), 'a'\n"])

    def test_negates_each_filter_of_a_comprehension_on_its_own(self):
        self.assertEqual(
            described("x = [name for name in names if name if other(name)]\n", "negate filter"),
            [
                "x = [name for name in names if (not (name)) if other(name)]\n",
                "x = [name for name in names if name if (not (other(name)))]\n",
            ],
        )
        self.assertEqual(
            described("x = {key: value for key, value in pairs for item in value if item}\n", "negate filter"),
            ["x = {key: value for key, value in pairs for item in value if (not (item))}\n"],
        )

    def test_a_comprehension_without_a_filter_has_no_negation(self):
        self.assertEqual(changes("x = [name for name in names]\n"), [(1, "delete statement", "pass\n")])

    def test_a_pass_has_no_mutant(self):
        self.assertEqual(changes("pass\n"), [])


class ReturnTest(unittest.TestCase):
    def test_an_early_return_gives_none(self):
        self.assertEqual(
            changes("def first():\n    if a:\n        return 1\n    return 2\n"),
            [
                (2, "negate if", "def first():\n    if (not (a)):\n        return 1\n    return 2\n"),
                (2, "delete statement", "def first():\n    pass\n    return 2\n"),
                (4, "delete statement", "def first():\n    if a:\n        return 1\n    pass\n"),
                (3, "delete statement", "def first():\n    if a:\n        pass\n    return 2\n"),
                (3, "return None", "def first():\n    if a:\n        return None\n    return 2\n"),
                (4, "2 -> 3", "def first():\n    if a:\n        return 1\n    return 3\n"),
                (3, "1 -> 2", "def first():\n    if a:\n        return 2\n    return 2\n"),
            ],
        )

    def test_the_last_return_of_a_function_is_only_deleted(self):
        self.assertEqual(described("async def first():\n    return value\n", "return None"), [])
        self.assertEqual(described("def first():\n    return value\n", "return None"), [])

    def test_a_return_that_gives_none_already_stays(self):
        self.assertEqual(described("def first():\n    return\n    call()\n", "return None"), [])
        self.assertEqual(described("def first():\n    return None\n    call()\n", "return None"), [])
        self.assertEqual(
            described("def first():\n    return value\n    call()\n", "return None"),
            ["def first():\n    return None\n    call()\n"],
        )


class MutantsTest(unittest.TestCase):
    def test_gives_the_path_and_line_of_each_mutant(self):
        self.assertEqual(mutate("x = 1\n")[1], Mutant("sample.py", 1, "1 -> 2", "x = 2\n"))

    def test_line_starts_are_byte_offsets(self):
        self.assertEqual(python_mutants.line_starts("é\nab\n".encode()), [0, 3, 6])


if __name__ == "__main__":
    unittest.main()
