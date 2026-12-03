"""
Mutants of a shell script, line by line, since bash has no parser here.

Each mutant deletes one command (the command lines of tests/shell/shell_coverage.py; one that starts
where a block closes, as done | awk, keeps the closing word; on a line of commands joined by ;, as
{ echo "$a"; return; }, also each one alone; and each stage of each pipeline on the line, the first
one by : and the others by cat, but a last one that opens a block, as the loop header of
find | sort | while read -r file; do, stays; the pipelines inside each $( ) of the line too, nested
or in double quotes) or one line of a heredoc body (a unit file, a desktop entry), or makes one
swap from SWAPS in the code of a line: test operators, && and ||, exit statuses, numbers, options,
the condition of an if, a while or an until; < and > from PLACED_SWAPS, which tell [[ ]] from the
rest of the line; and an append, >>, that truncates (>), where it redirects: not in quotes, [[ ]] or
arithmetic. Comments and blank lines stay as they are.
"""

import re

from tests.mutation import Mutant, distinct
from tests.shell import shell_coverage

SWAPS = (
    (r" -eq ", " -ne "),
    (r" -ne ", " -eq "),
    (r" == ", " != "),
    (r" != ", " == "),
    (r" -gt ", " -ge "),
    (r" -ge ", " -gt "),
    (r" -lt ", " -le "),
    (r" -le ", " -lt "),
    (r" <= ", " < "),
    (r"\[\[ -z ", "[[ -n "),
    (r"\[\[ -n ", "[[ -z "),
    (r"\[\[ ! ", "[[ "),
    (r"\bif ! ", "if "),
    # The if of the shell, not awk's if (...)
    (r"\bif (?![!(])", "if ! "),
    # The condition of a loop, which ends in ; do on its line: not the word in a message
    (r"\bwhile ! (?=.*;\s*do\b)", "while "),
    (r"\bwhile (?![!(])(?=.*;\s*do\b)", "while ! "),
    (r"\buntil ! (?=.*;\s*do\b)", "until "),
    (r"\buntil (?![!(])(?=.*;\s*do\b)", "until ! "),
    (r"!(?=[A-Za-z_])", ""),
    (r"\|\|", "&&"),
    (r"&&", "||"),
    (r"\breturn 0\b", "return 1"),
    (r"\breturn 1\b", "return 0"),
    (r"\bexit 0\b", "exit 1"),
    (r"\bexit 1\b", "exit 0"),
    (r"\b1\b", "2"),
    (r"\bcontinue\b", ":"),
    (r"\bnext\b", ""),
    (r" -f ", " -e "),
    (r" -d ", " -e "),
    (r"\^", ""),
    (r"\$\"", '"'),
    (r"-qx", "-q"),
    (r"head -n 1", "cat"),
    (r"tail -1", "cat"),
    (r"sort -u", "cat"),
    (r"echo on ", "echo off "),
    (r"echo off ", "echo on "),
    (r"%%", "%"),
    (r"##", "#"),
)
# Swaps that hold only inside [[ ]] (True), where < and > compare strings and <= and >= are no
# operators, or only outside it (False): in (( )), or a redirection
PLACED_SWAPS = (
    (r" < ", " <= ", False),
    (r" > ", " >= ", False),
    (r" < ", " > ", True),
    (r" > ", " < ", True),
)
# An append, which the mutant turns into a redirection that truncates the file
APPEND = re.compile(r">>")
# Arithmetic, (( )) or $(( )), up to the first )) after it: there >> is a shift
ARITHMETIC = re.compile(r"\(\(.*?\)\)")
# A comment starts with a # at the start of a word: ${1##*/} and $# are code
COMMENT = re.compile(r"(^|\s)#")
# A case arm that starts a command on its line, pattern) command, ending in ;; when the arm does
# (patterns joined by |, as gdm3 | gdm)
CASE_ARM = re.compile(r"^(?P<pattern>\s*[^\s()|]+(\s*\|\s*[^\s()|]+)*\))\s.*?(?P<end>(\s*;;\s*(#.*)?)?)$")
# What ends a command in masked code: ; and the ;; of a case arm
SEPARATOR = re.compile(r";;?")
# What comes before the command in its part of the line: then, do or else, and up to the last
# operator, opening brace or case pattern
COMMAND_PREFIX = re.compile(r"\s*((then|do|else)(?!\S))?(.*(\|\||(?<!>)\||&&|(?<!\S)\{(?!\S)|\)))?\s*")
# A part of the line that holds no command of its own: it opens or closes a block, or is empty
NOT_COMMAND = re.compile(r"(if|while|until|for|case|esac|fi|done|\})(?!\S)|$")
# A pipe between two stages of a pipeline, in masked code: not ||, >| or |& (which bash 3.2 lacks)
PIPE = re.compile(r"(?<![|>])\|(?![|&])")
# What ends a pipeline, in masked code: ;, the ;; of a case arm, && and ||
LIST_OPERATOR = re.compile(r";;?|&&|\|\|")
# A last stage that opens a block, from where its pipe ends: a loop header, an if, a case, a group
# or a subshell, whose rest bash would no longer parse after a cat in its place
BLOCK_HEADER = re.compile(r"\s*(\(|(\{|while|until|for|select|if|case)(?!\S))")
# What comes before the first stage of a pipeline that is a condition: if, while, until and !
CONDITION = re.compile(r"(\s*(if|while|until|!)(?!\S))*")
# What opens a command substitution: $(, but not the $(( of arithmetic
SUBSTITUTION = re.compile(r"\$\((?!\()")
# The word case, in masked code
CASE = re.compile(r"(?<!\S)case(?!\S)")


def code_end(line):
    """Where the code of the line ends: at its comment, or at the line end."""
    found = COMMENT.search(line)
    if found is None:
        return len(line)

    return found.start()


def deletion(path, lines, start, span, openers):
    """The command at start deleted. A heredoc it opened stays one, read by ":": its body would
    otherwise run as commands, and the mutant would only fail by "command not found"."""
    mutated = list(lines)
    for number in span:
        mutated[number - 1] = ""

    heredocs = [openers[number] for number in sorted(span) if number in openers]
    mutated[start - 1] = deleted_line(lines[start - 1], " ".join([":", *heredocs]))
    return Mutant(path, start, "delete command", "\n".join(mutated))


def deleted_line(line, replacement):
    """What stands for the deleted command that starts the line: a case arm keeps its pattern and its
    ;;, and a closing word its block, which bash needs to parse the case or the block."""
    arm = CASE_ARM.match(line)
    if arm is not None:
        return f"{arm['pattern']} {replacement}{arm['end']}"

    # A command that starts on the line a block closes on, as done | awk
    closing = shell_coverage.CLOSING.match(line)
    if closing is not None:
        return after_closing(line, closing, replacement)

    return replacement


def after_closing(line, closing, replacement):
    """The closing word and what the line has up to the operator that runs its command (the first
    one outside quotes and parentheses followed by a command, see shell_coverage.command_operator),
    then the replacement: done | awk ... gives done | :, and done; } | cat gives done; } | :. With no
    such operator the line only redirects the block, as done < <(a | b), and the redirections go:
    done; :."""
    operator = shell_coverage.command_operator(line)
    if operator is None:
        return f"{closing.group()}; {replacement}"

    kept = line[: operator.end("operator")]
    # done <<EOF | sort: the kept part reads the heredoc already, and a second one would swallow
    # the rest of the script
    if shell_coverage.heredoc_opener(kept, "") is not None:
        return f"{kept} :"

    return f"{kept} {replacement}"


def joined_commands(line):
    """(start, end) of each command of the line that ; or ;; ends or follows."""
    code = shell_coverage.masked(line)
    separators = list(SEPARATOR.finditer(code))
    starts = [0, *(found.end() for found in separators)]
    ends = [*(found.start() for found in separators), len(code)]
    found = (command_in(code, start, end) for start, end in zip(starts, ends))
    return [command for command in found if command is not None]


def command_in(code, start, end):
    """(start, end) of the command in the part of the masked code from start to end, after the
    operator, brace, then, do or case pattern it follows; None when the part has only a keyword,
    a closing brace or nothing."""
    part = code[start:end]
    prefix = COMMAND_PREFIX.match(part)
    text = part[prefix.end() :].rstrip()
    if NOT_COMMAND.match(text):
        return None

    return start + prefix.end(), start + prefix.end() + len(text)


def command_deletions(path, lines, start):
    """Each command of a line of two or more joined by ; deleted on its own, a : in its place."""
    line = lines[start - 1]
    commands = joined_commands(line)
    if len(commands) < 2:
        return []

    return [command_deletion(path, lines, start, command) for command in commands]


def command_deletion(path, lines, start, command):
    mutated = list(lines)
    line = lines[start - 1]
    mutated[start - 1] = f"{line[: command[0]]}:{line[command[1] :]}"
    return Mutant(path, start, "delete joined command", "\n".join(mutated))


def stage_deletions(path, lines, start):
    """Each stage of each pipeline on the line deleted on its own: the first stage gives : (a
    closing word there stays, as in } | sort), one after a pipe cat, so the stages after it still
    read what came before. A last stage that opens a block stays, as the loop header of
    } | sort | while read -r file; do, whose do the deletion of the whole line drops. The pipelines
    inside each $( ) of the line lose their stages the same way (see substitutions)."""
    line = lines[start - 1]
    found = [
        *pipeline_stages(line, pipeline_code(line)),
        *(replacement for span in substitutions(line) for replacement in substitution_stages(line, *span)),
    ]
    return [stage_deletion(path, lines, start, replacement) for replacement in found]


def pipeline_stages(line, code):
    """[(start, end, text)] for each stage of each pipeline in the masked code of the line."""
    return [replacement for run in runs(code) for replacement in stage_replacements(line, code, *run)]


def substitutions(line):
    """(start, end) of the code inside each $( ) of the line that closes on it, nested ones and those
    in double quotes too; not one in single quotes, escaped or in a comment, and not $(( )), which is
    arithmetic. Backquotes stay out."""
    code = {position for position, state in shell_coverage.walk(line, "") if not state.endswith("'")}
    starts = [found.end() for found in SUBSTITUTION.finditer(line) if found.start() in code]
    ends = [substitution_end(line, start) for start in starts]
    return [(start, end) for start, end in zip(starts, ends) if end is not None]


def substitution_end(line, start):
    """The position of the ) that closes the $( ) whose code starts at start, or None when it does not
    close on the line. That code starts inside the $( ), where walk counts the parentheses."""
    closed = (position for position, state in shell_coverage.walk(line[start:], "(") if not state)
    after = next(closed, None)
    if after is None:
        return None

    return start + after - 1


def substitution_stages(line, start, end):
    """[(start, end, text)] for each stage of each pipeline in the code of the line from start to end,
    the inside of a $( ); [] when it holds a case, whose patterns end in a ) that would end it too
    soon, and whose | join patterns."""
    inside = line[start:end]
    code = shell_coverage.masked(inside)
    if CASE.search(code) is not None:
        return []

    return [(begin + start, stop + start, text) for begin, stop, text in pipeline_stages(inside, code)]


def pipeline_code(line):
    """The masked code of the line (see shell_coverage.masked), with _ for each | of the case
    pattern it starts with, as gdm3 | gdm): one there joins patterns, not stages."""
    code = shell_coverage.masked(line)
    arm = CASE_ARM.match(line)
    if arm is None:
        return code

    end = arm.end("pattern")
    return code[:end].replace("|", "_") + code[end:]


def runs(code):
    """(start, end) of each part of the masked code that ;, ;;, && or || ends or follows: each holds
    one pipeline at most."""
    operators = list(LIST_OPERATOR.finditer(code))
    starts = [0, *(found.end() for found in operators)]
    ends = [*(found.start() for found in operators), len(code)]
    return list(zip(starts, ends))


def stage_replacements(line, code, begin, end):
    """[(start, end, text)] for each stage of the pipeline from begin to end in the masked code; []
    when that part has no pipe."""
    pipes = list(PIPE.finditer(code, begin, end))
    if not pipes:
        return []

    middle = [(pipe.end(), after.start(), " cat ") for pipe, after in zip(pipes, pipes[1:])]
    return [*first_stage(code, begin, pipes[0].start()), *middle, *last_stage(line, code, pipes[-1].end(), end)]


def first_stage(code, begin, end):
    """[(start, end, ":")] for the command of the first stage of a pipeline, from begin to end in
    the masked code, after the if, while, until or ! of a condition; [] when it is a closing word,
    as } | sort."""
    command = command_in(code, CONDITION.match(code, begin).end(), end)
    if command is None:
        return []

    return [(*command, ":")]


def last_stage(line, code, begin, end):
    """[(begin, stop, " cat")] for the last stage of a pipeline, from where its pipe ends (begin) to
    end in the masked code: the command with its redirections, without the blanks after them; []
    when it opens a block (see BLOCK_HEADER)."""
    if BLOCK_HEADER.match(line, begin) is not None:
        return []

    return [(begin, begin + len(code[begin:end].rstrip()), " cat")]


def stage_deletion(path, lines, start, replacement):
    begin, end, text = replacement
    mutated = list(lines)
    line = lines[start - 1]
    mutated[start - 1] = f"{line[:begin]}{text}{line[end:]}"
    return Mutant(path, start, "delete pipeline stage", "\n".join(mutated))


def heredoc_deletion(path, lines, number):
    mutated = lines[: number - 1] + lines[number:]
    return Mutant(path, number, "delete heredoc line", "\n".join(mutated))


def test_positions(line):
    """The positions of the line inside [[ ]], outside quotes and the parentheses nested in it."""
    inside = set()
    openers = []
    for position, state in shell_coverage.walk(line, ""):
        if state:
            continue

        openers = opened(line, position, openers)
        if openers[-1:] == ["["]:
            inside.add(position)

    return inside


def opened(line, position, openers):
    """What is open after the character at position, innermost last: [ for [[, ( for a parenthesis."""
    if line.startswith(("[[", "("), position):
        return [*openers, line[position]]

    if line.startswith(("]]", ")"), position):
        return openers[:-1]

    return openers


def redirection_positions(line):
    """The positions of the line where a redirection can stand: outside quotes, [[ ]] and
    arithmetic."""
    unquoted = {position for position, state in shell_coverage.walk(line, "") if not state}
    arithmetic = {position for found in ARITHMETIC.finditer(line) for position in range(*found.span())}
    return unquoted - test_positions(line) - arithmetic


def swaps(path, lines, index):
    line = lines[index]
    code = line[: code_end(line)]
    tests = test_positions(line)
    everywhere = [(match, replacement) for pattern, replacement in SWAPS for match in re.finditer(pattern, code)]
    placed = [
        (match, replacement)
        for pattern, replacement, in_test in PLACED_SWAPS
        for match in re.finditer(pattern, code)
        if (match.start() in tests) == in_test
    ]
    redirections = redirection_positions(line)
    appends = [(match, ">") for match in APPEND.finditer(code) if match.start() in redirections]
    return [swapped(path, lines, index, match, replacement) for match, replacement in everywhere + placed + appends]


def swapped(path, lines, index, match, replacement):
    line = lines[index]
    mutated = list(lines)
    mutated[index] = line[: match.start()] + replacement + line[match.end() :]
    return Mutant(path, index + 1, f"'{match.group(0)}' -> '{replacement}'", "\n".join(mutated))


def mutants(root, path):
    """Every mutant of the shell script at path (relative to root)."""
    text = (root / path).read_text()
    lines = text.split("\n")
    commands, bodies, openers = shell_coverage.scan(root / path)
    found = [deletion(path, lines, start, span, openers) for start, span in commands.items()]
    # A command over several lines, or one that opens a heredoc, is deleted only whole
    single = [start for start, span in commands.items() if len(span) == 1 and start not in openers]
    found.extend(mutant for start in single for mutant in command_deletions(path, lines, start))
    found.extend(mutant for start in single for mutant in stage_deletions(path, lines, start))
    found.extend(heredoc_deletion(path, lines, number) for number in bodies if lines[number - 1].strip())
    found.extend(mutant for index in range(len(lines)) for mutant in swaps(path, lines, index))
    return distinct(found, text)
