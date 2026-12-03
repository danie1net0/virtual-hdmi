"""
Line coverage of the shell scripts, from the xtrace recorded by the tests
(COVERAGE=file, see lib.sh). Lists the command lines that no test executed.

  python3 tests/shell/shell_coverage.py TRACE_FILE script.sh [script.sh ...]

Not counted: comments, blank lines, heredoc bodies, string or command continuation
with "\\", structure lines (fi, done, esac, ;;, {, }, ), then, do), a closing word that runs no
command after it on its line (done < "$1/files", } > file, ) 2>/dev/null, done &, fi ;;, done; },
or an operator that only opens a block whose commands start on the next line: fi || {, done | (),
case patterns alone on a line (on), gdm3 | gdm), on) # note, or an empty arm, *) ;;) and function
headers (name() { or name() (); bash does not record those lines in the xtrace. It does record a
closing line where |, ||, &&, ; or & runs a command: done | awk, fi || exit 1. A substitution in a
redirection of the block (done < <(a), done > "$(a)") is structure too: bash records it on the
closing line only at the top level, and inside a function on its header line (name() {) or its
closing ) (name() ( in bash 5).
"""

import re
import sys
from pathlib import Path

# A marker anywhere on a line: bash 3.2 can write the trace of a background job and the one of the
# shell on the same line, "+@@a.sh:1@@ +@@a.sh:6@@ for word in waita"
TRACE = re.compile(r"\++@@(?P<path>[^:@\n]+):(?P<line>\d+)@@ ")
STRUCTURE = re.compile(r"^\s*(fi|done|esac|;;|\}|\)|then|do|\{)\s*(#.*)?$")
FUNCTION = re.compile(r"^\s*[\w-]+\(\)\s*[{(]\s*$")
# <<WORD, <<-WORD, <<'WORD' or <<"WORD"; not <<<, and not a shift: $((...)) is matched whole first
HEREDOC = re.compile(r"\$\(\([^()]*\)\)|(?<!<)(?P<operator><<-?)\s*(?P<quote>['\"]?)(?P<word>[A-Za-z_]\w*)(?P=quote)")
# Case patterns alone on their line, joined by | with or without blanks (on), gdm3 | gdm), --help|-h)),
# with an empty arm (*) ;;) or a comment after them
CASE_PATTERN = re.compile(r"^\s*[^\s()|]+(\s*\|\s*[^\s()|]+)*\)\s*(;;\s*)?(#.*)?$")
# A word that closes a block, followed by a space, an operator or a redirection: not done=1 or find
CLOSING = re.compile(r"^\s*(done|fi|esac|\}|\))(?=[\s|&;<>])")
# What runs a command on a closing line, in its masked code: |, ||, &&, ; or &, then a command that
# is not another closing word (done; }) or the ;; of a case arm; not >| or the & of a redirection
# (2>&1, &>file)
RUNS_COMMAND = re.compile(r"(?P<operator>\|\||&&|(?<!>)\||;|(?<![<>])&(?!>))\s*(?!(done|fi|esac|\}|\))([\s|&;<>]|$))[^\s;&|]")
# What follows an operator that only opens a block, in the code of the line: fi || {, done | (
BLOCK_OPENING = re.compile(r"\s*[{(]\s*")
# What opens parentheses or [[ ]], or closes them, for masked
NESTING = (("[[", 1), ("]]", -1), ("(", 1), (")", -1))


def quote_state(line, state):
    """The quoting at the end of the line, starting from state (see walk)."""
    return walk(line, state)[-1][1]


def walk(line, state):
    """[(position, state before the character there)] for the code of the line, then the end state.

    A state is the stack of what is open, innermost last: "" for nothing, ' and " for quotes, and (
    for a $( opened inside double quotes, where quotes open again, or for a parenthesis inside it.
    The code ends at a comment, which starts only outside them all."""
    steps = []
    position = 0
    while position < len(line) and not comment_starts(line, position, state):
        steps.append((position, state))
        position, state = step(line, position, state)

    steps.append((position, state))
    return steps


def continues(line, state):
    """True if the code of the line, starting from state, ends in a backslash that joins the next line
    to it: one in a comment, in single quotes or escaped by another joins nothing."""
    return walk(line, state)[-1][0] > len(line)


def comment_starts(line, position, state):
    """A # starts a comment only at the start of a word, outside every quote: $# is code."""
    return not state and line[position] == "#" and not line[position - 1:position].strip()


def step(line, position, state):
    """(position, state) after the character at position."""
    innermost = state[-1:]
    # A backslash outside single quotes hides the next character
    if line[position] == "\\" and innermost != "'":
        return position + 2, state

    if innermost == "'":
        return position + 1, single_quoted(line[position], state)

    if innermost == '"':
        return double_quoted(line, position, state)

    return position + 1, unquoted(line[position], state)


def single_quoted(character, state):
    if character == "'":
        return state[:-1]

    return state


def double_quoted(line, position, state):
    if line.startswith("$(", position):
        return position + 2, state + "("

    if line[position] == '"':
        return position + 1, state[:-1]

    return position + 1, state


def unquoted(character, state):
    """The state after a character outside quotes: at the top level or inside a $( of a double quote."""
    if character in "'\"":
        return state + character

    # Parentheses count only inside a $( of a double quote
    if not state:
        return state

    if character == "(":
        return state + "("

    if character == ")":
        return state[:-1]

    return state


def command_start(line, number):
    """number if the line starts a command that bash records in the xtrace; None otherwise."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None

    if STRUCTURE.match(line) or FUNCTION.match(line) or CASE_PATTERN.match(line) or closing_only(line):
        return None

    return number


def closing_only(line):
    """True for a closing word that runs no command after it on its line: done < "$1/files"."""
    return CLOSING.match(line) is not None and command_operator(line) is None


def command_operator(line):
    """The match of RUNS_COMMAND in the masked code of the line whose operator (its group operator)
    is the first one to run a command on the line, or None. One followed only by { or ( runs none
    there: the commands of the block it opens start on the next line, as in fi || {."""
    code = masked(line)
    found = (match for match in RUNS_COMMAND.finditer(code) if not opens_block(line, match.end("operator"), len(code)))
    return next(found, None)


def opens_block(line, start, end):
    """True if the code of the line from start to end only opens a block: { or (, and blanks."""
    return BLOCK_OPENING.fullmatch(line, start, end) is not None


def masked(line):
    """The code of the line with _ for each character that is quoted, escaped, or inside
    parentheses ($(...), ((...)), a subshell) or [[ ]]: a ; or an operator there ends no command. The
    comment goes."""
    steps = walk(line, "")
    characters = ["_"] * steps[-1][0]
    depth = 0
    for position, state in steps[:-1]:
        if state:
            continue

        # A case pattern's ) closes nothing
        after = max(depth + nesting(line, position), 0)
        if max(depth, after) == 0:
            characters[position] = line[position]

        depth = after

    return "".join(characters)


def nesting(line, position):
    """1 where the line opens parentheses or [[ ]], -1 where it closes them, 0 elsewhere."""
    return next((change for opening, change in NESTING if line.startswith(opening, position)), 0)


def heredoc_after(heredoc, stripped):
    """The heredoc still open after this line, or None if the line closes it."""
    if stripped == heredoc:
        return None

    return heredoc


def executable_lines(path):
    """{command line: lines it spans}; a multi-line string counts in any of them."""
    return scan(path)[0]


def heredoc_lines(path):
    """The lines of the heredoc bodies, without their end markers."""
    return scan(path)[1]


def heredoc_opener(line, state):
    """The heredoc marker the line opens, starting from state, or None: one in a quote or a comment
    opens nothing."""
    outside = {position for position, inside in walk(line, state) if not inside}
    return next((found for found in HEREDOC.finditer(line) if found["word"] and found.start() in outside), None)


def scan(path):
    """(executable_lines, heredoc_lines, openers) of the script at path; openers maps each line that
    opens a heredoc to its operator and quoted word, as <<'EOF'."""
    lines = path.read_text().splitlines()
    result = {}
    bodies = []
    openers = {}
    heredoc = None
    quote = ""
    continued = False
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if heredoc:
            heredoc = heredoc_after(heredoc, stripped)
            bodies.append((number, heredoc))
            continue

        # A line inside a closing word's redirection, as done > "a + newline + b", belongs to no command
        inside = quote or continued
        if inside and command:
            result[command].add(number)

        if not inside:
            command = command_start(line, number)

        if not inside and command:
            result[command] = {number}

        found = heredoc_opener(line, quote)
        continued = continues(line, quote)
        quote = quote_state(line, quote)
        if found:
            heredoc = found["word"]
            openers[number] = f"{found['operator']}'{heredoc}'"

    return result, [number for number, still_open in bodies if still_open], openers


def traced_lines(trace):
    """The (path, line) of every marker in the text TRACE"""
    return [(found["path"], int(found["line"])) for found in TRACE.finditer(trace)]


def hits(trace_file):
    found = {}
    for path, line in traced_lines(Path(trace_file).read_text(errors="replace")):
        found.setdefault(str(Path(path).resolve()), set()).add(line)

    return found


def main(command_line_arguments):
    trace, scripts = command_line_arguments[0], [Path(script).resolve() for script in command_line_arguments[1:]]
    executed = hits(trace)
    total = covered = 0
    for script in scripts:
        lines = executable_lines(script)
        seen = executed.get(str(script), set())
        missing = sorted(number for number, span in lines.items() if not span & seen)
        total += len(lines)
        covered += len(lines) - len(missing)
        text = script.read_text().splitlines()
        print(f"{script.name}: {len(lines) - len(missing)}/{len(lines)} lines")
        for number in missing:
            print(f"   {number}: {text[number - 1].strip()}")

    print(f"TOTAL: {covered}/{total} lines ({100 * covered / max(total, 1):.1f}%)")
    if covered != total:
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
