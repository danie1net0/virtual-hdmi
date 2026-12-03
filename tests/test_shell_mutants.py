"""Tests of tests/mutation/shell_mutants.py, which finds the mutants of a shell script."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.mutation import Mutant, scope, shell_mutants

ROOT = Path(__file__).resolve().parent.parent

# A line of code and one of the lines its swaps give
SWAPPED = (
    ('[[ "$a" -eq 2 ]]', '[[ "$a" -ne 2 ]]'),
    ('[[ "$a" -ne 2 ]]', '[[ "$a" -eq 2 ]]'),
    ('[[ "$a" == b ]]', '[[ "$a" != b ]]'),
    ('[[ "$a" != b ]]', '[[ "$a" == b ]]'),
    ('[[ "$a" -gt 2 ]]', '[[ "$a" -ge 2 ]]'),
    ('[[ "$a" -ge 2 ]]', '[[ "$a" -gt 2 ]]'),
    ('[[ "$a" -lt 2 ]]', '[[ "$a" -le 2 ]]'),
    ('[[ "$a" -le 2 ]]', '[[ "$a" -lt 2 ]]'),
    ("(( a < 2 ))", "(( a <= 2 ))"),
    ("(( a <= 2 ))", "(( a < 2 ))"),
    ("(( a > 2 ))", "(( a >= 2 ))"),
    ('[[ "$a" < "$b" ]]', '[[ "$a" > "$b" ]]'),
    ('[[ "$a" > "$b" ]]', '[[ "$a" < "$b" ]]'),
    ('[[ -z "$a" ]]', '[[ -n "$a" ]]'),
    ('[[ -n "$a" ]]', '[[ -z "$a" ]]'),
    ('[[ ! -e "$a" ]]', '[[ -e "$a" ]]'),
    ("if ! true; then", "if true; then"),
    ("if true; then", "if ! true; then"),
    ('if [[ -e a ]]; then', 'if ! [[ -e a ]]; then'),
    ('while [[ -L "$a" ]]; do', 'while ! [[ -L "$a" ]]; do'),
    ("while ! true; do", "while true; do"),
    ('until [[ -L "$a" ]]; do', 'until ! [[ -L "$a" ]]; do'),
    ("until ! true; do", "until true; do"),
    ("awk '!done'", "awk 'done'"),
    ("true || false", "true && false"),
    ("true && false", "true || false"),
    ("return 0", "return 1"),
    ("return 1", "return 0"),
    ("exit 0", "exit 1"),
    ("exit 1", "exit 0"),
    ("sleep 1", "sleep 2"),
    ("[[ -e a ]] || continue", "[[ -e a ]] || :"),
    ("awk '{ next }'", "awk '{  }'"),
    ('[[ -f "$a" ]]', '[[ -e "$a" ]]'),
    ('[[ -d "$a" ]]', '[[ -e "$a" ]]'),
    ("grep '^a'", "grep 'a'"),
    ('echo $"a"', 'echo "a"'),
    ("grep -qx a", "grep -q a"),
    ("head -n 1 file", "cat file"),
    ("tail -1 file", "cat file"),
    ("sort -u file", "cat file"),
    ("echo on > file", "echo off > file"),
    ("echo off > file", "echo on > file"),
    ('echo "${a%%-*}"', 'echo "${a%-*}"'),
    ('echo "${a##*/}"', 'echo "${a#*/}"'),
    ('echo a >> "$file"', 'echo a > "$file"'),
)


def mutate(source):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "sample.sh").write_text(source)
        return shell_mutants.mutants(root, "sample.sh")


def changes(source):
    return [(mutant.line, mutant.description, mutant.text) for mutant in mutate(source)]


def loop(header):
    """A script whose loop starts on the line header and echoes each file."""
    return f"{header}\n    echo \"$file\"\ndone\n"


def syntax_errors(text):
    """What bash -n says of the script: nothing when it parses."""
    return subprocess.run(["bash", "-n"], input=text, capture_output=True, text=True).stderr


def stage_deleted(line, stage, text):
    """The line with the whole stage of its pipeline that starts with stage replaced by text: up to
    the next pipe, ; or the end of the line."""
    begin = line.index(stage)
    rest = line[begin + len(stage) :]
    stop = min((position for position in (rest.find(" |"), rest.find(";")) if position >= 0), default=len(rest))
    return f"{line[:begin]}{text}{rest[stop:]}"


class SwapTest(unittest.TestCase):
    def test_each_swap_changes_the_code(self):
        for line, swapped in SWAPPED:
            with self.subTest(line=line):
                mutated = [mutant.text for mutant in mutate(f"#!/usr/bin/env bash\n{line}\n")]
                self.assertIn(f"#!/usr/bin/env bash\n{swapped}\n", mutated)

    def test_each_match_is_one_mutant(self):
        self.assertEqual(
            changes("exit 1 || exit 1\n"),
            [
                (1, "delete command", ":\n"),
                (1, "'||' -> '&&'", "exit 1 && exit 1\n"),
                (1, "'exit 1' -> 'exit 0'", "exit 0 || exit 1\n"),
                (1, "'exit 1' -> 'exit 0'", "exit 1 || exit 0\n"),
                (1, "'1' -> '2'", "exit 2 || exit 1\n"),
                (1, "'1' -> '2'", "exit 1 || exit 2\n"),
            ],
        )

    def test_comments_stay(self):
        self.assertEqual(
            changes("#!/usr/bin/env bash\n# exit 1 here\necho a \\\n    b  # exit 1\nname=\"${1##*/}\"\n"),
            [
                (3, "delete command", "#!/usr/bin/env bash\n# exit 1 here\n:\n\nname=\"${1##*/}\"\n"),
                (5, "delete command", "#!/usr/bin/env bash\n# exit 1 here\necho a \\\n    b  # exit 1\n:\n"),
                (5, "'1' -> '2'", "#!/usr/bin/env bash\n# exit 1 here\necho a \\\n    b  # exit 1\nname=\"${2##*/}\"\n"),
                (5, "'##' -> '#'", "#!/usr/bin/env bash\n# exit 1 here\necho a \\\n    b  # exit 1\nname=\"${1#*/}\"\n"),
            ],
        )

    def test_compares_strings_the_other_way_inside_a_test_and_redirects_outside_it(self):
        # Inside [[ ]] <= and >= are no operators; a quote or a $( there is outside it again
        lines = (
            ("[[ $(a) > b ]] && c > d", ["[[ $(a) > b ]] && c >= d", "[[ $(a) < b ]] && c > d"]),
            ("[[ a < b ]] || c < d", ["[[ a < b ]] || c <= d", "[[ a > b ]] || c < d"]),
            ('x=$([[ "$a" > "$b" ]] && echo y)', ['x=$([[ "$a" < "$b" ]] && echo y)']),
            ('[[ "$a" == ")" && "$b" > "$c" ]]', ['[[ "$a" == ")" && "$b" < "$c" ]]']),
            ('[[ "$(wc -c < "$a")" -eq 2 ]]', ['[[ "$(wc -c <= "$a")" -eq 2 ]]']),
            ('echo "[[" > file', ['echo "[[" >= file']),
        )
        for line, swapped in lines:
            with self.subTest(line=line):
                found = [mutant for mutant in mutate(f"{line}\n") if mutant.description.startswith(("' <", "' >"))]
                self.assertEqual([mutant.text for mutant in found], [f"{text}\n" for text in swapped])
                for mutant in found:
                    self.assertEqual(syntax_errors(mutant.text), "", mutant.text)

    def test_an_append_truncates_only_where_it_redirects(self):
        # Not in quotes, a comment, [[ ]] or arithmetic, where >> is text or a shift
        lines = (
            ('echo a >> "$file"', ['echo a > "$file"']),
            (': >>"$file"', [': >"$file"']),
            ('echo a 7>> "$log" &>> out', ['echo a 7> "$log" &>> out', 'echo a 7>> "$log" &> out']),
            ("( echo a >> file )", ["( echo a > file )"]),
            ("(( a >> 1 )) && echo a >> file", ["(( a >> 1 )) && echo a > file"]),
            ("echo $(( (a) >> b )) >> file", ["echo $(( (a) >> b )) > file"]),
            ('echo "a >> b" \'>>\' >> file  # >> note', ['echo "a >> b" \'>>\' > file  # >> note']),
            ('[[ "$a" >> "$b" ]] || echo a >> file', ['[[ "$a" >> "$b" ]] || echo a > file']),
        )
        for line, swapped in lines:
            with self.subTest(line=line):
                found = [mutant for mutant in mutate(f"{line}\n") if mutant.description == "'>>' -> '>'"]
                self.assertEqual([mutant.text for mutant in found], [f"{text}\n" for text in swapped])

    def test_an_append_gives_no_other_redirection_swap(self):
        found = [mutant for mutant in mutate('echo a >> "$file"\n') if mutant.description != "delete command"]
        self.assertEqual([(mutant.description, mutant.text) for mutant in found], [("'>>' -> '>'", 'echo a > "$file"\n')])
        self.assertEqual(syntax_errors(found[0].text), "")

    def test_the_appends_of_the_scripts_give_valid_mutants(self):
        for script in ("scripts/auto-login.sh", "scripts/install-edid.sh"):
            with self.subTest(script=script):
                found = [mutant for mutant in shell_mutants.mutants(ROOT, script) if mutant.description == "'>>' -> '>'"]
                self.assertNotEqual(found, [])
                for mutant in found:
                    self.assertEqual(syntax_errors(mutant.text), "", mutant.line)

    def test_the_string_order_test_of_install_edid_gives_valid_mutants(self):
        lines = (ROOT / "scripts/install-edid.sh").read_text().split("\n")
        number = next(index for index, line in enumerate(lines, 1) if '"$file" < "$GRUB_DROP_IN" ]]' in line)
        found = [
            mutant
            for mutant in shell_mutants.mutants(ROOT, "scripts/install-edid.sh")
            if mutant.line == number and mutant.description.startswith(("' <", "' >"))
        ]
        self.assertEqual([mutant.description for mutant in found], ["' < ' -> ' > '"])
        self.assertEqual(syntax_errors(found[0].text), "")

    def test_negates_no_if_of_awk(self):
        self.assertEqual(changes("awk '{ if (a) print }'\n"), [(1, "delete command", ":\n")])

    def test_negates_no_while_or_until_of_awk_or_of_a_message(self):
        # A loop's condition ends in ; do on its line, as a message seldom does
        for line in ("awk '{ while (a) b() }'", 'echo "wait while it runs"', 'echo "until it ends"'):
            with self.subTest(line=line):
                self.assertEqual(changes(f"{line}\n"), [(1, "delete command", ":\n")])

    def test_deletes_each_line_of_a_heredoc_body_but_not_blank_ones(self):
        source = "cat >unit <<EOF\n[Unit]\n\nWants=gdm.service\nEOF\n"
        self.assertEqual(
            changes(source),
            [
                # The body stays a heredoc, read by ":", not commands
                (1, "delete command", ": <<'EOF'\n[Unit]\n\nWants=gdm.service\nEOF\n"),
                (2, "delete heredoc line", "cat >unit <<EOF\n\nWants=gdm.service\nEOF\n"),
                (4, "delete heredoc line", "cat >unit <<EOF\n[Unit]\n\nEOF\n"),
            ],
        )

    def test_deleting_a_continued_command_keeps_the_heredoc_it_opens(self):
        source = "cat >unit \\\n    <<-'END'\n\tline\n\tEND\n"
        self.assertEqual(changes(source)[0], (1, "delete command", ": <<-'END'\n\n\tline\n\tEND\n"))

    def test_deleting_the_command_of_a_case_arm_keeps_its_pattern(self):
        source = (
            'case "$1" in\n'
            "    gdm3 | gdm) configure_gdm ;;\n"
            '    --help|-h) echo "$HELP"; exit 2 ;;  # help\n'
            '    "" | -*) echo "a)" \\\n'
            "        more\n"
            "        ;;\n"
            "    *)\n"
            "        shift\n"
            "        ;;\n"
            "esac\n"
        )
        deleted = [mutant for mutant in mutate(source) if mutant.description == "delete command"]
        self.assertEqual(
            [(mutant.line, mutant.text.split("\n")[mutant.line - 1]) for mutant in deleted],
            [(1, ":"), (2, "    gdm3 | gdm) : ;;"), (3, "    --help|-h) : ;;  # help"), (4, '    "" | -*) :'), (8, ":")],
        )
        # The lines the command continues on go with it, and the ;; of the arm stays
        self.assertEqual(deleted[3].text.split("\n")[3:6], ['    "" | -*) :', "", "        ;;"])

    def test_a_case_pattern_alone_on_its_line_is_no_command_to_delete(self):
        # Patterns joined by a spaced |, with a comment after them, or with an empty arm
        source = 'case "$1" in\n    gdm3 | gdm)\n        a\n        ;;\n    on) # note\n        b\n        ;;\n    *) ;;\nesac\n'
        deleted = [mutant for mutant in mutate(source) if mutant.description == "delete command"]
        self.assertEqual([mutant.line for mutant in deleted], [1, 3, 6])
        for mutant in deleted[1:]:
            self.assertEqual(syntax_errors(mutant.text), "", mutant.text)

    def test_a_case_arm_keeps_a_double_semicolon_with_no_blank_before_it(self):
        self.assertEqual(shell_mutants.deleted_line("    a) cmd;;", ":"), "    a) :;;")
        self.assertEqual(shell_mutants.deleted_line("    a) cmd;;  # note", ":"), "    a) :;;  # note")
        source = 'case "$1" in\n    a) cmd;;\nesac\n'
        self.assertEqual(changes(source)[1], (2, "delete command", 'case "$1" in\n    a) :;;\nesac\n'))
        self.assertEqual(syntax_errors(changes(source)[1][2]), "")

    def test_a_command_that_only_looks_like_a_case_arm_is_deleted_whole(self):
        for line in ('echo "a)" ;;', "x=$(a) b ;;", "a)b ;;", "a | b c) d ;;"):
            with self.subTest(line=line):
                self.assertEqual(changes(f"{line}\n")[0], (1, "delete command", ":\n"))

    def test_gives_the_path_and_line_of_each_mutant(self):
        self.assertEqual(mutate("true\nexit 0\n")[2], Mutant("sample.sh", 2, "'exit 0' -> 'exit 1'", "true\nexit 1\n"))


class ClosingLineTest(unittest.TestCase):
    def test_deleting_the_command_after_a_closing_word_keeps_the_block(self):
        source = "for file in a b; do\n    cat \"$file\"\ndone | awk '{ print }' \\\n    -v name=1\n"
        deleted = [mutant for mutant in mutate(source) if mutant.description == "delete command" and mutant.line == 3]
        self.assertEqual([mutant.text for mutant in deleted], ["for file in a b; do\n    cat \"$file\"\ndone | :\n\n"])
        self.assertEqual(syntax_errors(deleted[0].text), "")

    def test_the_closing_word_keeps_what_comes_before_the_operator_that_runs_its_command(self):
        lines = (
            ('    } > "a|b;c" | sed x', '    } > "a|b;c" | :'),
            ("} 2>&1 >| out &> log; echo a", "} 2>&1 >| out &> log; :"),
            ("fi && echo a || echo b", "fi && :"),
            ("done || exit 1  # note", "done || :"),
            (") |& tee log", ") |& :"),
            ("esac & wait", "esac & :"),
            ("done;echo a", "done; :"),
            # The first operator runs no command when another closing word follows it
            ("    done; } | cat", "    done; } | :"),
            ("    fi; } || exit 1", "    fi; } || :"),
            ("    fi; done | sort", "    fi; done | :"),
            ("fi || { echo b; }", "fi || :"),
        )
        for line, deleted in lines:
            with self.subTest(line=line):
                self.assertEqual(shell_mutants.deleted_line(line, ":"), deleted)

    def test_deleting_the_command_after_a_second_closing_word_keeps_both_blocks(self):
        source = (
            "{\n    for word in a; do\n        echo \"$word\"\n    done; } | cat\n"
            "{\n    if true; then\n        false\n    fi; } || exit 1\n"
        )
        deleted = [mutant for mutant in mutate(source) if mutant.description == "delete command" and mutant.line in (4, 8)]
        self.assertEqual(
            [(mutant.line, mutant.text.split("\n")[mutant.line - 1]) for mutant in deleted],
            [(4, "    done; } | :"), (8, "    fi; } || :")],
        )
        for mutant in deleted:
            self.assertEqual(syntax_errors(mutant.text), "", mutant.text)

    def test_a_closing_line_whose_operator_only_opens_a_block_is_no_command_to_delete(self):
        # bash records no line for it: the commands of the block start on the next line
        source = (
            "for word in a; do\n    echo \"$word\"\ndone | {\n    cat\n}\n"
            "if true; then\n    false\nfi || (\n    echo b\n)\n"
        )
        deleted = [mutant for mutant in mutate(source) if mutant.description == "delete command"]
        self.assertEqual([mutant.line for mutant in deleted], [1, 2, 4, 6, 7, 9])
        # The commands inside the blocks go alone; deleting a for or an if breaks its block, as anywhere
        for mutant in deleted[1:3] + deleted[4:]:
            self.assertEqual(syntax_errors(mutant.text), "", mutant.text)

    def test_a_closing_line_that_only_redirects_loses_its_redirections(self):
        self.assertEqual(shell_mutants.deleted_line("    done < file  # a | b", ":"), "    done; :")
        self.assertEqual(shell_mutants.deleted_line('done > "$(a)" <<EOF', ": <<'EOF'"), "done; : <<'EOF'")

    def test_a_closing_line_that_only_redirects_is_no_command_to_delete(self):
        # bash records no line for it, so the coverage does not count it either
        for closing in ('done < "$1/files"', "done <<EOF\na\nEOF", "done >> out 2>&1", "done < <(a | b)", "done &"):
            with self.subTest(closing=closing):
                source = f"while read -r line; do\n    echo \"$line\"\n{closing}\necho after\n"
                deleted = [mutant.line for mutant in mutate(source) if mutant.description == "delete command"]
                self.assertEqual(deleted, [1, 2, len(source.split("\n")) - 1])

    def test_an_operator_inside_a_process_substitution_is_not_the_first_one(self):
        self.assertEqual(shell_mutants.deleted_line("done < <(printf a | sort)", ":"), "done; :")
        self.assertEqual(shell_mutants.deleted_line("done < <(a | b) | sort", ":"), "done < <(a | b) | :")
        source = "while read -r line; do\n    echo \"$line\"\ndone < <(printf a | sort) | cat\n"
        deleted = [mutant for mutant in mutate(source) if mutant.description == "delete command" and mutant.line == 3]
        self.assertEqual(
            [mutant.text for mutant in deleted], ["while read -r line; do\n    echo \"$line\"\ndone < <(printf a | sort) | :\n"]
        )
        self.assertEqual(syntax_errors(deleted[0].text), "")

    def test_a_closing_line_that_keeps_its_heredoc_opens_no_second_one(self):
        source = "while read -r line; do\n    echo \"$line\"\ndone <<EOF | sort\na\nEOF\necho after\n"
        deleted = [mutant for mutant in mutate(source) if mutant.description == "delete command" and mutant.line == 3]
        self.assertEqual(
            [mutant.text for mutant in deleted],
            ["while read -r line; do\n    echo \"$line\"\ndone <<EOF | :\na\nEOF\necho after\n"],
        )
        self.assertEqual(syntax_errors(deleted[0].text), "")
        self.assertEqual(shell_mutants.deleted_line("done <<'EOF' && sort", ": <<'EOF'"), "done <<'EOF' && :")

    def test_a_word_that_only_starts_like_a_closing_word_is_deleted_whole(self):
        for line in ("file=1", "done=1", "fi_name", "})", '"}" | cat'):
            with self.subTest(line=line):
                self.assertEqual(shell_mutants.deleted_line(line, ":"), ":")

    def test_the_closing_line_of_install_edid_gives_a_valid_mutant(self):
        lines = (ROOT / "scripts/install-edid.sh").read_text().split("\n")
        number = next(index for index, line in enumerate(lines, 1) if line.strip().startswith("done | awk"))
        mutant = next(
            found
            for found in shell_mutants.mutants(ROOT, "scripts/install-edid.sh")
            if found.line == number and found.description == "delete command"
        )
        self.assertEqual(mutant.text.split("\n")[number - 1], "    done | :")
        self.assertEqual(syntax_errors(mutant.text), "")


class JoinedCommandTest(unittest.TestCase):
    def joined(self, line):
        """The line of each mutant that deletes one command of the line, and what bash -n says of it."""
        found = [mutant for mutant in mutate(f"{line}\n") if mutant.description == "delete joined command"]
        for mutant in found:
            self.assertEqual(syntax_errors(mutant.text), "", mutant.text)

        return [mutant.text.split("\n")[0] for mutant in found]

    def test_deletes_each_command_of_a_group_on_its_own(self):
        self.assertEqual(
            self.joined('[[ -e a ]] || { echo "a; b"; return; }'),
            ['[[ -e a ]] || { :; return; }', '[[ -e a ]] || { echo "a; b"; :; }'],
        )
        self.assertEqual(self.joined("{ a; b; } > file"), ["{ :; b; } > file", "{ a; :; } > file"])

    def test_deletes_each_command_of_a_case_arm_and_keeps_its_pattern(self):
        source = 'case "$1" in\n    --help|-h) echo "$HELP"; exit 0 ;;\n    *) a; REOPEN="$(b)" ;;\nesac\n'
        deleted = [mutant for mutant in mutate(source) if mutant.description == "delete joined command"]
        self.assertEqual(
            [(mutant.line, mutant.text.split("\n")[mutant.line - 1]) for mutant in deleted],
            [
                (2, "    --help|-h) :; exit 0 ;;"),
                (2, '    --help|-h) echo "$HELP"; : ;;'),
                (3, '    *) :; REOPEN="$(b)" ;;'),
                (3, "    *) a; : ;;"),
            ],
        )
        for mutant in deleted:
            self.assertEqual(syntax_errors(mutant.text), "", mutant.text)

        self.assertEqual(
            self.joined('case "$a" in b/*) echo "c" >&2; exit 1 ;; esac'),
            ['case "$a" in b/*) :; exit 1 ;; esac', 'case "$a" in b/*) echo "c" >&2; : ;; esac'],
        )

    def test_deletes_the_command_after_an_operator_then_or_do(self):
        lines = (
            ("a && b; c", ["a && :; c", "a && b; :"]),
            ("a | b; c", ["a | :; c", "a | b; :"]),
            ("a >| file; c", [":; c", "a >| file; :"]),
            ("while a; do b; c; done", ["while a; do :; c; done", "while a; do b; :; done"]),
            ("if a; then b; c; fi", ["if a; then :; c; fi", "if a; then b; :; fi"]),
            ("echo do it; doit", [":; doit", "echo do it; :"]),
            ("echo ${a} {b,c}; d", [":; d", "echo ${a} {b,c}; :"]),
            ("find . -exec rm {} \\;; echo a", [":; echo a", "find . -exec rm {} \\;; :"]),
            ("a; b  # c; d", [":; b  # c; d", "a; :  # c; d"]),
        )
        for line, deleted in lines:
            with self.subTest(line=line):
                self.assertEqual(self.joined(line), deleted)

    def test_a_semicolon_inside_parentheses_or_a_test_separates_nothing(self):
        lines = (
            ("x=$(a; b) c; d", [":; d", "x=$(a; b) c; :"]),
            ("x=$( (a); b); c", [":; c", "x=$( (a); b); :"]),
            ("x=$([[ -n a ]] && b); c", [":; c", "x=$([[ -n a ]] && b); :"]),
            ("[[ -n a && -n b ]]; c", [":; c", "[[ -n a && -n b ]]; :"]),
        )
        for line, deleted in lines:
            with self.subTest(line=line):
                self.assertEqual(self.joined(line), deleted)

    def test_a_line_with_one_command_has_no_joined_deletion(self):
        for line in (
            "for ((attempt = 0; attempt < 2; attempt++)); do",
            'for file in "$@"; do',
            "if a; then",
            "until a; do",
            "if a; then b; fi",
            'case "$a" in b) return 0 ;; esac',
            "[[ -e a ]] || { echo a; }",
            "done; a",
            'echo "a; b"',
        ):
            with self.subTest(line=line):
                self.assertEqual(self.joined(line), [])

    def test_a_command_over_several_lines_or_with_a_heredoc_is_deleted_only_whole(self):
        self.assertEqual(self.joined("a; b \\\n    c"), [])
        self.assertEqual(self.joined("cat <<EOF; echo a\nbody\nEOF"), [])


class PipelineStageTest(unittest.TestCase):
    def stages(self, source, number=1):
        """The line of each mutant that deletes one stage of a pipeline, checked by bash -n."""
        found = [mutant for mutant in mutate(source) if mutant.description == "delete pipeline stage"]
        for mutant in found:
            self.assertEqual(mutant.line, number)
            self.assertEqual(syntax_errors(mutant.text), "", mutant.text)

        return [mutant.text.split("\n")[number - 1] for mutant in found]

    def test_deletes_each_stage_that_feeds_a_loop_and_keeps_its_header(self):
        lines = (
            (
                "find . -name a | sort | while read -r file; do",
                [": | sort | while read -r file; do", "find . -name a | cat | while read -r file; do"],
            ),
            (
                "    a | b | until read -r file; do",
                ["    : | b | until read -r file; do", "    a | cat | until read -r file; do"],
            ),
            ("a|for file in b; do", [":|for file in b; do"]),
            ("a | select file in b; do", [": | select file in b; do"]),
        )
        for header, deleted in lines:
            with self.subTest(header=header):
                self.assertEqual(self.stages(loop(header)), deleted)

    def test_a_closing_word_first_stays(self):
        source = "{\n    echo a\n} | version_order | while IFS= read -r file; do\n    echo \"$file\"\ndone\n"
        self.assertEqual(self.stages(source, 3), ["} | cat | while IFS= read -r file; do"])
        source = "{\n    echo a\n} | while IFS= read -r file; do\n    echo \"$file\"\ndone\n"
        self.assertEqual(self.stages(source, 3), [])

    def test_deletes_each_stage_of_every_pipeline_on_the_line(self):
        lines = (
            ("a | b", [": | b", "a | cat"]),
            ("a|b", [":|b", "a| cat"]),
            ("a | b | c", [": | b | c", "a | cat | c", "a | b | cat"]),
            ("a | b | c | d", [": | b | c | d", "a | cat | c | d", "a | b | cat | d", "a | b | c | cat"]),
            ("    a | b >&2", ["    : | b >&2", "    a | cat"]),
            ("a | b  # note | c", [": | b  # note | c", "a | cat  # note | c"]),
            ('a "$1" | b \'c | d\'', [': | b \'c | d\'', 'a "$1" | cat']),
            ("a | b; c | d", [": | b; c | d", "a | cat; c | d", "a | b; : | d", "a | b; c | cat"]),
            ("a | b && c", [": | b && c", "a | cat && c"]),
            ("[[ -n a ]] || b | c", ["[[ -n a ]] || : | c", "[[ -n a ]] || b | cat"]),
            ("{ a | b; }", ["{ : | b; }", "{ a | cat; }"]),
            ('x="$(a | b)" | c', [": | c", 'x="$(a | b)" | cat', 'x="$(: | b)" | c', 'x="$(a | cat)" | c']),
        )
        for line, deleted in lines:
            with self.subTest(line=line):
                self.assertEqual(self.stages(f"{line}\n"), deleted)

    def test_a_closing_word_first_stays_and_the_last_stage_goes(self):
        self.assertEqual(self.stages("{\n    echo a\n} | sort\n", 3), ["} | cat"])
        self.assertEqual(self.stages("for a in b; do\n    echo a\ndone | b >&2\n", 3), ["done | cat"])

    def test_the_first_stage_of_a_condition_follows_its_keyword(self):
        lines = (
            ("if a | b; then\n    c\nfi\n", ["if : | b; then", "if a | cat; then"]),
            ("if ! a | b; then\n    c\nfi\n", ["if ! : | b; then", "if ! a | cat; then"]),
            ("while a | b; do\n    c\ndone\n", ["while : | b; do", "while a | cat; do"]),
            ("until ! a | b; do\n    c\ndone\n", ["until ! : | b; do", "until ! a | cat; do"]),
            ("! a | b\n", ["! : | b", "! a | cat"]),
        )
        for source, deleted in lines:
            with self.subTest(source=source):
                self.assertEqual(self.stages(source), deleted)

    def test_a_word_that_only_starts_like_a_keyword_is_the_first_stage(self):
        self.assertEqual(self.stages("ifconfig | b\n"), [": | b", "ifconfig | cat"])
        self.assertEqual(self.stages("a | whilst\n"), [": | whilst", "a | cat"])
        self.assertEqual(self.stages("a | b while c\n"), [": | b while c", "a | cat"])

    def test_a_last_stage_that_opens_a_block_stays(self):
        lines = (
            ("a | { b; }", [": | { b; }"]),
            ("a | ( b )", [": | ( b )"]),
            ("a | (b)", [": | (b)"]),
            ("a | if b; then c; fi", [": | if b; then c; fi"]),
            ('a | case "$b" in c) d ;; esac', [': | case "$b" in c) d ;; esac']),
            ("a | for file in b; do c; done", [": | for file in b; do c; done"]),
            (
                "a | while read -r file; do b | c; done",
                [
                    ": | while read -r file; do b | c; done",
                    "a | while read -r file; do : | c; done",
                    "a | while read -r file; do b | cat; done",
                ],
            ),
            (
                "while read -r file; do a | b; done",
                ["while read -r file; do : | b; done", "while read -r file; do a | cat; done"],
            ),
        )
        for line, deleted in lines:
            with self.subTest(line=line):
                self.assertEqual(self.stages(f"{line}\n"), deleted)

    def test_the_pipes_of_a_case_pattern_join_no_stages(self):
        source = 'case "$1" in\n    gdm3 | gdm) a | b ;;\n    --help|-h) a; b|c ;;\n    "" | -*) a ;;\nesac\n'
        found = [mutant for mutant in mutate(source) if mutant.description == "delete pipeline stage"]
        for mutant in found:
            self.assertEqual(syntax_errors(mutant.text), "", mutant.text)

        self.assertEqual(
            [(mutant.line, mutant.text.split("\n")[mutant.line - 1]) for mutant in found],
            [
                (2, "    gdm3 | gdm) : | b ;;"),
                (2, "    gdm3 | gdm) a | cat ;;"),
                (3, "    --help|-h) a; :|c ;;"),
                (3, "    --help|-h) a; b| cat ;;"),
            ],
        )

    def test_the_pipeline_starts_after_the_last_list_operator(self):
        lines = (
            (loop("a && b | c | for file in d; do"), ["a && : | c | for file in d; do", "a && b | cat | for file in d; do"]),
            (
                loop("a | b || c | while read -r file; do"),
                [
                    ": | b || c | while read -r file; do",
                    "a | cat || c | while read -r file; do",
                    "a | b || : | while read -r file; do",
                ],
            ),
            (
                loop("a | b; c | while read -r file; do"),
                [
                    ": | b; c | while read -r file; do",
                    "a | cat; c | while read -r file; do",
                    "a | b; : | while read -r file; do",
                ],
            ),
            (loop("if a; then b | while read -r file; do") + "fi\n", ["if a; then : | while read -r file; do"]),
        )
        for source, deleted in lines:
            with self.subTest(source=source):
                self.assertEqual(self.stages(source), deleted)

    def test_a_stage_that_is_already_cat_gives_no_second_mutant(self):
        self.assertEqual(self.stages(loop("a | cat | while read -r file; do")), [": | cat | while read -r file; do"])
        texts = [mutant.text for mutant in mutate(loop("a | sort -u | while read -r file; do"))]
        self.assertEqual(texts.count(loop("a | cat | while read -r file; do")), 1)
        self.assertEqual(self.stages("a | cat\n"), [": | cat"])
        texts = [mutant.text for mutant in mutate("a | sort -u\n")]
        self.assertEqual(texts.count("a | cat\n"), 1)

    def test_a_line_with_no_pipe_between_stages_has_no_stage_deletion(self):
        for line in (
            "echo a",
            'echo "a | b"',
            "echo 'a | b'",
            "echo a\\|b",
            "(a | b)",
            "echo '$(a | b)'",
            "echo \\$(a | b)",
            "x=$((a | b))",
            "x=$(a | b",
            "a  # $(b | c)",
            'x="$(case "$a" in b | c) d ;; esac)"',
            'x="$(case "$a" in (b | c) d | e ;; esac)"',
            "[[ a || b ]]",
            "a || b",
            "a || while read -r file; do b; done",
            "a >| b",
            "a |& b",
            "gdm3 | gdm) a ;;",
            "--help|-h) a; b ;;",
            "a  # b | c",
        ):
            with self.subTest(line=line):
                self.assertEqual(self.stages(f"{line}\n"), [])

    def test_deletes_each_stage_of_every_pipeline_inside_a_substitution(self):
        lines = (
            ("x=$(a | b)", ["x=$(: | b)", "x=$(a | cat)"]),
            ('x="$(a | b)"', ['x="$(: | b)"', 'x="$(a | cat)"']),
            ('x="$(a | b | c)"', ['x="$(: | b | c)"', 'x="$(a | cat | c)"', 'x="$(a | b | cat)"']),
            (
                "[[ \"$(wc -c < \"$1\" | tr -d ' ')\" -eq 256 ]]",
                ["[[ \"$(: | tr -d ' ')\" -eq 256 ]]", "[[ \"$(wc -c < \"$1\" | cat)\" -eq 256 ]]"],
            ),
            (
                'x="$(a "$(b | c)" | d)"',
                ['x="$(: | d)"', 'x="$(a "$(b | c)" | cat)"', 'x="$(a "$(: | c)" | d)"', 'x="$(a "$(b | cat)" | d)"'],
            ),
            (
                "x=$(a | b) y=$(c | d)",
                ["x=$(: | b) y=$(c | d)", "x=$(a | cat) y=$(c | d)", "x=$(a | b) y=$(: | d)", "x=$(a | b) y=$(c | cat)"],
            ),
            ("x=$(a || b | c)", ["x=$(a || : | c)", "x=$(a || b | cat)"]),
            (
                'x=$([[ -n "$a" || -z b ]] && c | d)',
                ['x=$([[ -n "$a" || -z b ]] && : | d)', 'x=$([[ -n "$a" || -z b ]] && c | cat)'],
            ),
            ("x=\"$(a 'b | c' \"d | e\" | f)\"", ['x="$(: | f)"', "x=\"$(a 'b | c' \"d | e\" | cat)\""]),
            ("x=$( (a | b) | c )", ["x=$( : | c )", "x=$( (a | b) | cat )"]),
            ("x=$(a | while read -r b; do c; done)", ["x=$(: | while read -r b; do c; done)"]),
            ("x=$(( $(a | b) + 1 ))", ["x=$(( $(: | b) + 1 ))", "x=$(( $(a | cat) + 1 ))"]),
            ("x=$(a | b)  # $(c | d)", ["x=$(: | b)  # $(c | d)", "x=$(a | cat)  # $(c | d)"]),
        )
        for line, deleted in lines:
            with self.subTest(line=line):
                self.assertEqual(self.stages(f"{line}\n"), deleted)

    def test_a_substitution_after_a_case_pattern_loses_its_stages(self):
        source = 'case "$1" in\n    a | b) x="$(c | d)" ;;\nesac\n'
        self.assertEqual(self.stages(source, 2), ['    a | b) x="$(: | d)" ;;', '    a | b) x="$(c | cat)" ;;'])

    def test_a_substitution_that_feeds_a_loop_loses_its_stages(self):
        self.assertEqual(
            self.stages(loop("for file in $(a | b); do")),
            ["for file in $(: | b); do", "for file in $(a | cat); do"],
        )

    def test_a_command_over_several_lines_or_with_a_heredoc_keeps_its_stages(self):
        self.assertEqual(self.stages(loop("a \\\n    | b | while read -r file; do")), [])
        self.assertEqual(self.stages(loop("cat <<EOF | sort | while read -r file; do\nbody\nEOF")), [])

    def test_the_pipelines_of_install_edid_that_feed_a_loop_give_valid_mutants(self):
        lines = (ROOT / "scripts/install-edid.sh").read_text().split("\n")
        mutants = shell_mutants.mutants(ROOT, "scripts/install-edid.sh")
        found = [mutant for mutant in mutants if mutant.description == "delete pipeline stage"]
        reading = "| while IFS= read -r number; do"
        sorting = f"| LC_ALL=C awk \"$program\" | LC_ALL=C sort | awk -F '\\t' '{{ print $NF }}' {reading}"
        printing = "    printf '%s\\n' \"${lines[@]}\""
        expected = (
            ("} | version_order | while IFS= read -r version", ["    } | cat | while IFS= read -r version; do"]),
            ("} | version_order | while IFS= read -r file", ["    } | cat | while IFS= read -r file; do"]),
            ("} | while IFS= read -r file; do", []),
            ('find "$COMMAND_LINE_FOLDER"', ["    : | while IFS= read -r file; do"]),
            ("other_command_line_files before | while", ["    : | while IFS= read -r file; do"]),
            (
                sorting,
                [
                    f"    : {sorting}",
                    f"{printing} | cat | LC_ALL=C sort | awk -F '\\t' '{{ print $NF }}' {reading}",
                    f"{printing} | LC_ALL=C awk \"$program\" | cat | awk -F '\\t' '{{ print $NF }}' {reading}",
                    f"{printing} | LC_ALL=C awk \"$program\" | LC_ALL=C sort | cat {reading}",
                ],
            ),
        )
        for content, deleted in expected:
            with self.subTest(content=content):
                number = next(index for index, line in enumerate(lines, 1) if content in line)
                self.assertEqual([mutant.text.split("\n")[number - 1] for mutant in found if mutant.line == number], deleted)

        for mutant in found:
            self.assertEqual(syntax_errors(mutant.text), "", mutant.line)

    def test_the_substitution_that_feeds_the_loop_of_keep_session_loses_each_stage(self):
        lines = (ROOT / "scripts/keep-session.sh").read_text().split("\n")
        number = next(index for index, line in enumerate(lines, 1) if "for id in $(loginctl" in line)
        found = [
            mutant.text.split("\n")[number - 1]
            for mutant in shell_mutants.mutants(ROOT, "scripts/keep-session.sh")
            if mutant.line == number and mutant.description == "delete pipeline stage"
        ]
        self.assertEqual(
            found,
            [
                "    for id in $(: | awk '{print $1}'); do",
                "    for id in $(loginctl list-sessions --no-legend | cat); do",
            ],
        )

    def test_the_filters_of_the_scripts_lose_each_stage(self):
        # The script, what finds the line, and each stage the mutants delete with what stands for it
        expected = (
            ("get.sh", "| tar -xz", (('curl -fsSL "$archive"', ":"), (' tar -xz -C "$work"', " cat"))),
            ("scripts/auto-login.sh", "| sed -e", (("printf '%s' \"$1\"", ":"), (" sed -e 's/", " cat"))),
            ("scripts/auto-login.sh", "| head -n 1", (("sed -n 's/^Exec=//p'", ":"), (" head -n 1", " cat"))),
            ("scripts/install-edid.sh", "| awk '/^[^#]/'", (("arguments_content", ":"), (" awk '/^[^#]/'", " cat"))),
            ("scripts/install-edid.sh", "| sed 's/^/    /'", (("grep -lsE", ":"), (" sed 's/^/    /' >&2", " cat"))),
            ("scripts/install-edid.sh", "| grep -q systemd-boot", (("tr -d '\\000'", ":"), (" grep -q systemd-boot", " cat"))),
            ("scripts/install-edid.sh", "} | version_order", ((" version_order", " cat"),)),
            ("scripts/install-xfce.sh", "apt-cache policy", (("LC_ALL=C apt-cache", ":"), (" grep -q 'Candidate", " cat"))),
        )
        for script, content, deleted in expected:
            with self.subTest(script=script, content=content):
                lines = (ROOT / script).read_text().split("\n")
                number = next(index for index, line in enumerate(lines, 1) if content in line)
                found = [mutant for mutant in shell_mutants.mutants(ROOT, script) if mutant.line == number]
                stages = [
                    mutant.text.split("\n")[number - 1] for mutant in found if mutant.description == "delete pipeline stage"
                ]
                self.assertEqual(stages, [stage_deleted(lines[number - 1], stage, text) for stage, text in deleted])

    def test_the_stage_mutants_of_every_script_parse(self):
        for script in scope.SHELL_TESTS:
            with self.subTest(script=script):
                found = [
                    mutant for mutant in shell_mutants.mutants(ROOT, script) if mutant.description == "delete pipeline stage"
                ]
                self.assertEqual([mutant.line for mutant in found if syntax_errors(mutant.text)], [])


class CodeEndTest(unittest.TestCase):
    def test_the_code_ends_at_the_comment(self):
        self.assertEqual(shell_mutants.code_end("echo a  # note"), 7)
        self.assertEqual(shell_mutants.code_end("# note"), 0)
        self.assertEqual(shell_mutants.code_end("    # note"), 3)

    def test_a_hash_inside_a_word_is_code(self):
        self.assertEqual(shell_mutants.code_end('echo "${1##*/}" $#'), 18)


if __name__ == "__main__":
    unittest.main()
