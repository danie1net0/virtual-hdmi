"""
Mutants of a Python source file, found through its syntax tree.

Each mutant changes one place: a comparison, a boolean, arithmetic or shift operator (an augmented
assignment's too, x += 1), a constant (bytes too; the literal parts of an f-string one at a time),
the condition of an if, a while or an assert, a filter of a comprehension, or a statement (deleted,
or a return that gives None). Docstrings and the format specs of f-strings stay as they are.
"""

import ast
import copy

from tests.mutation import Mutant, distinct

COMPARISON_SWAPS = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
}
BOOLEAN_SWAPS = {ast.And: ast.Or, ast.Or: ast.And}
OPERATOR_SWAPS = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
    ast.FloorDiv: ast.Div,
    ast.Mod: ast.FloorDiv,
    ast.BitOr: ast.BitAnd,
    ast.BitAnd: ast.BitOr,
    ast.LShift: ast.RShift,
    ast.RShift: ast.LShift,
}
CONSTANT_CHANGES = {
    bool: lambda value: not value,
    int: lambda value: value + 1,
    float: lambda value: value + 1,
    str: lambda value: f"XX{value}XX",
    bytes: lambda value: b"XX" + value + b"XX",
}
# Statements whose deletion breaks the file or only hides a name the tests then miss
KEPT_STATEMENTS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)
DOCUMENTED = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
# The statements whose condition a mutant negates, and the word that names each one
CONDITIONS = {ast.If: "if", ast.While: "while", ast.Assert: "assert"}
DESCRIPTION_LENGTH = 30


def parent_map(tree):
    return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def is_docstring(statement, parents):
    """True for the string that opens a module, class or function."""
    owner = parents.get(statement)
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
        and isinstance(owner, DOCUMENTED)
        and owner.body[0] is statement
    )


def parenthesized(node):
    return f"({ast.unparse(node)})"


def comparison_changes(node, _parents):
    if not isinstance(node, ast.Compare):
        return []

    return [comparison_change(node, index) for index in range(len(node.ops))]


def comparison_change(node, index):
    old = type(node.ops[index])
    new = COMPARISON_SWAPS[old]
    mutated = copy.deepcopy(node)
    mutated.ops[index] = new()
    return node, parenthesized(mutated), f"{old.__name__} -> {new.__name__}"


def boolean_changes(node, _parents):
    if not isinstance(node, ast.BoolOp):
        return []

    old = type(node.op)
    new = BOOLEAN_SWAPS[old]
    changes = [(node, parenthesized(ast.BoolOp(op=new(), values=node.values)), f"{old.__name__} -> {new.__name__}")]
    for index in range(len(node.values)):
        others = node.values[:index] + node.values[index + 1 :]
        changes.append((node, parenthesized(ast.BoolOp(op=node.op, values=others)), f"drop operand {index + 1}"))

    return changes


def not_changes(node, _parents):
    if not isinstance(node, ast.UnaryOp) or not isinstance(node.op, ast.Not):
        return []

    return [(node, parenthesized(node.operand), "drop not")]


# How each node with an arithmetic operator is written with the other one: an expression in
# parentheses, an augmented assignment (x += 1), which is a statement, as it is
OPERATOR_WRITERS = {ast.BinOp: parenthesized, ast.AugAssign: ast.unparse}


def operator_changes(node, _parents):
    if type(node) not in OPERATOR_WRITERS or type(node.op) not in OPERATOR_SWAPS:
        return []

    old = type(node.op)
    new = OPERATOR_SWAPS[old]
    mutated = copy.copy(node)
    mutated.op = new()
    return [(node, OPERATOR_WRITERS[type(node)](mutated), f"{old.__name__} -> {new.__name__}")]


def constant_changes(node, parents):
    if not isinstance(node, ast.Constant) or type(node.value) not in CONSTANT_CHANGES:
        return []

    # The literal parts of an f-string have no position of their own before Python 3.12
    if is_docstring(parents.get(node), parents) or isinstance(parents.get(node), ast.JoinedStr):
        return []

    replacement = repr(CONSTANT_CHANGES[type(node.value)](node.value))
    return [(node, replacement, f"{repr(node.value)[:DESCRIPTION_LENGTH]} -> {replacement[:DESCRIPTION_LENGTH]}")]


def joined_string_changes(node, parents):
    """Each literal part of an f-string changed. Before Python 3.12 a part has no position of its
    own, so the whole f-string is written again; "a" "b" f"{c}" is one f-string, and its plain parts
    would otherwise get no mutant at all."""
    if not isinstance(node, ast.JoinedStr) or isinstance(parents.get(node), ast.FormattedValue):
        return []

    return [joined_string_change(node, index) for index, part in enumerate(node.values) if isinstance(part, ast.Constant)]


def joined_string_change(node, index):
    old = node.values[index].value
    new = CONSTANT_CHANGES[str](old)
    mutated = copy.deepcopy(node)
    mutated.values[index] = ast.Constant(value=new)
    return node, ast.unparse(mutated), f"{repr(old)[:DESCRIPTION_LENGTH]} -> {repr(new)[:DESCRIPTION_LENGTH]}"


def negation(test, description):
    return test, f"(not {parenthesized(test)})", description


def condition_changes(node, _parents):
    """The condition of an if, a while or an assert negated, and each filter of a comprehension
    (the if of [name for name in names if name]) on its own."""
    if isinstance(node, ast.comprehension):
        return [negation(test, "negate filter") for test in node.ifs]

    if type(node) not in CONDITIONS:
        return []

    return [negation(node.test, f"negate {CONDITIONS[type(node)]}")]


def statement_changes(node, parents):
    if not isinstance(node, ast.stmt) or isinstance(node, KEPT_STATEMENTS) or is_docstring(node, parents):
        return []

    return [(node, "pass", "delete statement")]


def ends_function(node, parents):
    """Deleting the last return of a function already gives None."""
    function = parents.get(node)
    return isinstance(function, FUNCTIONS) and function.body[-1] is node


def return_changes(node, parents):
    # A bare return gives None already; a "return None" mutant of "return None" changes nothing
    if not isinstance(node, ast.Return) or node.value is None or ends_function(node, parents):
        return []

    return [(node, "return None", "return None")]


RULES = (
    comparison_changes,
    boolean_changes,
    not_changes,
    operator_changes,
    constant_changes,
    joined_string_changes,
    condition_changes,
    statement_changes,
    return_changes,
)


def line_starts(data):
    """The byte offset where each line starts; the syntax tree counts columns in UTF-8 bytes."""
    return [0, *(index + 1 for index, byte in enumerate(data) if byte == ord("\n"))]


def mutant(path, data, starts, change):
    node, replacement, description = change
    start = starts[node.lineno - 1] + node.col_offset
    end = starts[node.end_lineno - 1] + node.end_col_offset
    return Mutant(path, node.lineno, description, (data[:start] + replacement.encode() + data[end:]).decode())


def mutants(root, path):
    """Every mutant of the Python file at path (relative to root)."""
    source = (root / path).read_text()
    tree = ast.parse(source)
    parents = parent_map(tree)
    data = source.encode()
    starts = line_starts(data)
    found = [mutant(path, data, starts, change) for node in ast.walk(tree) for rule in RULES for change in rule(node, parents)]
    return distinct(found, source)
