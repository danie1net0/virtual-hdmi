"""Tests of tests/shell/shell_coverage.py, which measures the line coverage of the shell scripts."""

import contextlib
import importlib.util
import io
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SPECIFICATION = importlib.util.spec_from_file_location("shell_coverage", ROOT / "tests" / "shell" / "shell_coverage.py")
shell_coverage = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(shell_coverage)


class QuoteStateTest(unittest.TestCase):
    def test_a_line_without_quotes_keeps_the_state(self):
        self.assertEqual(shell_coverage.quote_state("echo hello", ""), "")
        self.assertEqual(shell_coverage.quote_state("still inside", "'"), "'")

    def test_an_opened_quote_stays_open(self):
        self.assertEqual(shell_coverage.quote_state("echo 'start", ""), "'")
        self.assertEqual(shell_coverage.quote_state('echo "start', ""), '"')

    def test_a_closed_quote_ends_the_state(self):
        self.assertEqual(shell_coverage.quote_state("echo 'a' \"b\"", ""), "")
        self.assertEqual(shell_coverage.quote_state("end'", "'"), "")

    def test_a_backslash_escapes_outside_single_quotes(self):
        self.assertEqual(shell_coverage.quote_state("echo \\' done", ""), "")
        self.assertEqual(shell_coverage.quote_state('inside \\" still', '"'), '"')
        self.assertEqual(shell_coverage.quote_state('"$(echo \\) "', ""), '"("')

    def test_a_backslash_does_not_escape_inside_single_quotes(self):
        self.assertEqual(shell_coverage.quote_state("a \\' b", "'"), "")

    def test_a_hash_inside_quotes_is_no_comment(self):
        self.assertEqual(shell_coverage.quote_state("echo 'a # b' done", ""), "")
        self.assertEqual(shell_coverage.quote_state('echo "$(echo #)" \'', ""), "'")

    def test_only_quotes_open_a_quote(self):
        self.assertEqual(shell_coverage.quote_state("echo X done", ""), "")

    def test_a_backslash_hides_one_character(self):
        self.assertEqual(shell_coverage.quote_state("echo \\'' done", ""), "'")

    def test_a_comment_ends_the_line(self):
        self.assertEqual(shell_coverage.quote_state("echo # it's a comment", ""), "")
        self.assertEqual(shell_coverage.quote_state("text # not a comment", "'"), "'")

    def test_a_hash_starts_a_comment_only_at_the_start_of_a_word(self):
        self.assertEqual(shell_coverage.quote_state("#'", ""), "")
        self.assertEqual(shell_coverage.quote_state("a\t#'", ""), "")
        self.assertEqual(shell_coverage.quote_state("[[ $# -gt 0 ]] '", ""), "'")
        self.assertEqual(shell_coverage.quote_state("a#'", ""), "'")

    def test_a_substitution_in_double_quotes_opens_quotes_again(self):
        self.assertEqual(shell_coverage.quote_state('"$("a")"', ""), "")
        self.assertEqual(shell_coverage.quote_state('"$(\'"\')"', ""), "")
        self.assertEqual(shell_coverage.quote_state('"$(tr \'"\'', ""), '"(')
        self.assertEqual(shell_coverage.quote_state('"$(a "b', ""), '"("')
        self.assertEqual(shell_coverage.quote_state('"$(a \'b', ""), '"(\'')

    def test_the_parenthesis_that_closes_the_substitution_returns_to_the_double_quote(self):
        self.assertEqual(shell_coverage.quote_state('"$(a) b', ""), '"')
        self.assertEqual(shell_coverage.quote_state('"$(a $(b) (c)', ""), '"(')
        self.assertEqual(shell_coverage.quote_state('"$(a "$(b)" \')\'', ""), '"(')
        self.assertEqual(shell_coverage.quote_state("a ')' b", '"('), '"(')

    def test_parentheses_outside_quotes_open_nothing(self):
        self.assertEqual(shell_coverage.quote_state("(a) $(b) ) '", ""), "'")
        self.assertEqual(shell_coverage.quote_state("( $(a '", ""), "'")
        self.assertEqual(shell_coverage.quote_state("( # it's", ""), "")

    def test_a_substitution_in_a_single_quote_is_text(self):
        self.assertEqual(shell_coverage.quote_state("'$(a' \"", ""), '"')

    def test_lines_that_once_looked_open(self):
        # scripts/install-edid.sh and scripts/auto-login.sh: each line closes all it opens
        for line in (
            """    words="$(tr '"' '\\n' < "$KERNELSTUB_CONFIGURATION")\"""",
            """    words="$(grubby --info=ALL | tr ' "' '\\n\\n')\"""",
            """    value="$(awk -F "[\\"']" -v key="$2" '/^\\[/ { general = ($0 ~ /^\\[general\\]/) } general && """
            """$1 ~ "^[[:space:]]*" key "[[:space:]]*=" { print $2; exit }' "$1")\"""",
        ):
            with self.subTest(line=line):
                self.assertEqual(shell_coverage.quote_state(line, ""), "")


class WalkTest(unittest.TestCase):
    def test_gives_the_state_before_each_character_and_at_the_end(self):
        self.assertEqual(shell_coverage.walk("a'b'", ""), [(0, ""), (1, ""), (2, "'"), (3, "'"), (4, "")])

    def test_a_backslash_steps_over_the_next_character(self):
        self.assertEqual(shell_coverage.walk("\\'a", ""), [(0, ""), (2, ""), (3, "")])

    def test_a_substitution_steps_over_its_two_characters(self):
        self.assertEqual(shell_coverage.walk('"$(a', ""), [(0, ""), (1, '"'), (3, '"('), (4, '"(')])

    def test_stops_at_a_comment(self):
        self.assertEqual(shell_coverage.walk("a #b", ""), [(0, ""), (1, ""), (2, "")])
        self.assertEqual(shell_coverage.walk("#", "'"), [(0, "'"), (1, "'")])


class ContinuesTest(unittest.TestCase):
    def test_a_backslash_at_the_end_of_the_code_joins_the_next_line(self):
        self.assertTrue(shell_coverage.continues("run one \\", ""))
        self.assertTrue(shell_coverage.continues('still "inside \\', '"'))

    def test_a_line_that_ends_otherwise_joins_nothing(self):
        for line, state in (
            ("run one", ""),
            ("", ""),
            ("cmd # note \\", ""),
            ("echo a\\\\", ""),
            ("still inside \\", "'"),
        ):
            with self.subTest(line=line, state=state):
                self.assertFalse(shell_coverage.continues(line, state))


class MaskedTest(unittest.TestCase):
    def test_masks_what_is_quoted_escaped_or_nested(self):
        self.assertEqual(shell_coverage.masked('a "b;c" \\; $(d; e) [[ f ]] g)  # h'), 'a "____ \\_ $______ ______] g)  ')


class CommandStartTest(unittest.TestCase):
    def test_lines_that_bash_does_not_trace(self):
        for line in ("", "   ", "# comment", "fi", "done", "esac", ";;", "}", ")", "then", "do", "{", "fi # end",
                     "name() {", "name() (", "check-session() {", "on)", "*)"):
            with self.subTest(line=line):
                self.assertIsNone(shell_coverage.command_start(line, 5))

    def test_case_patterns_alone_on_their_line_are_not_traced(self):
        # bash 3.2 and 5.2 record none of these lines, even when the arm runs
        for line in (
            "    gdm3 | gdm)",
            '    "" | -*)',
            "    --help|-h)",
            "    a |b| c)",
            "    on) # note",
            "    on)# note",
            "    *) ;;",
            "    x11 | gnome | kde | sway) ;;",
            "    *)  ;;  # nothing to do",
        ):
            with self.subTest(line=line):
                self.assertIsNone(shell_coverage.command_start(line, 5))

    def test_a_case_pattern_with_a_command_after_it_or_a_command_that_ends_in_a_parenthesis_counts(self):
        for line in (
            "    gdm3 | gdm) configure_gdm ;;",
            "    on) echo on # note",
            "    *) ;; echo",
            "    a | b c)",
            "    a || b)",
            "    printf a | sort)",
        ):
            with self.subTest(line=line):
                self.assertEqual(shell_coverage.command_start(line, 5), 5)

    def test_the_shebang_is_a_comment_and_a_first_line_command_counts(self):
        self.assertIsNone(shell_coverage.command_start("#!/usr/bin/env bash", 1))
        self.assertEqual(shell_coverage.command_start("echo first", 1), 1)

    def test_a_command_starts_on_its_line(self):
        self.assertEqual(shell_coverage.command_start("    echo hello", 7), 7)
        self.assertEqual(shell_coverage.command_start("on) echo on ;;", 3), 3)

    def test_a_closing_word_followed_only_by_redirections_is_not_traced(self):
        # bash 3.2 and 5.2 record none of these lines
        for line in (
            '    done < "$1/files"',
            "done < files  # read | write; $(a)",
            "} > file",
            ") 2>/dev/null",
            "fi > out",
            "esac > out",
            "done >> out 2>&1",
            "done < files > out",
            "done &>/dev/null",
            "done>out",
            "done <<EOF",
            'done <<< "$a"',
            "done ",
            # Traced only at the top level: inside a function bash records a substitution in a
            # redirection of the block on the function's header line, or on its closing )
            "done < <(printf 'x\\n')",
            'done > "$(echo out)"',
            "done > `echo out`",
            "done > >(cat)",
            'done <<< "$(echo x)"',
            "done < <(printf x) &",
            # Never traced: a background block, a redirection, an operator in quotes or arithmetic,
            # an operator with no command after it on the line, a closing word or ;; after ;
            "done &",
            "done > out &",
            "done & # note",
            "done >| out",
            'done > "a;b"',
            "done > 'a|b'",
            'done > "f$((n))"',
            "done |",
            "done &&",
            "done;",
            "    done; }",
            "    fi; done",
            "    esac ;;",
            "    fi ;;",
            "done; }>out",
            # An operator that only opens a block: its commands start on the next line
            "fi || {",
            "done | {",
            "fi || (",
            "done && {  # note",
            "done | (\t",
            "    fi; } || {",
            "done; } | (",
        ):
            with self.subTest(line=line):
                self.assertIsNone(shell_coverage.command_start(line, 5))

    def test_a_closing_line_that_runs_something_is_traced(self):
        # bash records the line of a pipe or an operator that runs a command after the closing word
        for line in (
            "done | awk '{ print }'",
            "done && echo after",
            "fi || exit 1",
            "done; echo after",
            "done & wait",
            "} & :",
            ") | cat",
            "done < <(printf x) | cat",
            'done > "$(echo out)" | cat',
            "done 2>&1 | cat",
            "done && : &",
            "    fi; done | cat",
            "done; done=1",
            "done=1 > out",
            "find . > out",
            "fi_name > out",
            # A block opened and run on the line, or a command after the operator that opens one
            "fi || { : b; }",
            "done | ( : )",
            "done | (( 1 ))",
            "    done; } | cat",
            "done | { cat; } | {",
        ):
            with self.subTest(line=line):
                self.assertEqual(shell_coverage.command_start(line, 5), 5)


class HeredocAfterTest(unittest.TestCase):
    def test_the_marker_closes_the_heredoc(self):
        self.assertIsNone(shell_coverage.heredoc_after("EOF", "EOF"))

    def test_other_lines_keep_it_open(self):
        self.assertEqual(shell_coverage.heredoc_after("EOF", "echo EOF"), "EOF")


class ExecutableLinesTest(unittest.TestCase):
    def script(self, text):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / "script.sh"
        path.write_text(text)
        return path

    def test_simple_commands(self):
        path = self.script("#!/usr/bin/env bash\n# comment\n\necho one\nif true; then\n    echo two\nfi\n")
        self.assertEqual(shell_coverage.executable_lines(path), {4: {4}, 5: {5}, 6: {6}})

    def test_a_multi_line_string_belongs_to_its_command(self):
        path = self.script("#!/bin/bash\nprogram='\n    { print }\n'\necho after\n")
        self.assertEqual(shell_coverage.executable_lines(path), {2: {2, 3, 4}, 5: {5}})

    def test_a_continued_command_spans_its_lines(self):
        path = self.script("#!/bin/bash\nrun one \\\n    two \\\n    three\necho after\n")
        self.assertEqual(shell_coverage.executable_lines(path), {2: {2, 3, 4}, 5: {5}})

    def test_a_heredoc_body_is_not_counted(self):
        path = self.script("#!/bin/bash\ncat <<'EOF'\nif x; then\nEOF\necho after\n")
        self.assertEqual(shell_coverage.executable_lines(path), {2: {2}, 5: {5}})

    def test_lists_the_heredoc_body_lines_without_the_end_marker(self):
        path = self.script("#!/bin/bash\ncat <<'EOF'\nif x; then\n\nEOF\necho after\ncat <<-END\n\tline\n\tEND\n")
        self.assertEqual(shell_coverage.heredoc_lines(path), [3, 4, 8])
        self.assertEqual(shell_coverage.scan(path), ({2: {2}, 6: {6}, 7: {7}}, [3, 4, 8], {2: "<<'EOF'", 7: "<<-'END'"}))

    def test_a_double_quoted_marker_opens_a_heredoc(self):
        path = self.script('#!/bin/bash\ncat <<"EOF"\nif x; then\nEOF\necho after\n')
        self.assertEqual(shell_coverage.scan(path), ({2: {2}, 5: {5}}, [3], {2: "<<'EOF'"}))

    def test_a_shift_or_a_here_string_opens_nothing(self):
        path = self.script("#!/bin/bash\necho $((1 << 2)) $((size << shift))\ncat <<< \"$a\"\ncat <<<word\necho after\n")
        self.assertEqual(shell_coverage.scan(path), ({2: {2}, 3: {3}, 4: {4}, 5: {5}}, [], {}))

    def test_a_heredoc_marker_in_a_comment_or_a_string_opens_nothing(self):
        path = self.script("#!/bin/bash\n# cat <<EOF\necho 'a <<EOF\nb'\necho after\n")
        self.assertEqual(shell_coverage.executable_lines(path), {3: {3, 4}, 5: {5}})

    def test_a_heredoc_marker_in_a_closed_string_or_a_trailing_comment_opens_nothing(self):
        path = self.script('#!/bin/bash\necho "usage: cat <<EOF"\necho \'<<EOF\'\ncmd # see <<EOF\necho after\n')
        self.assertEqual(shell_coverage.scan(path), ({2: {2}, 3: {3}, 4: {4}, 5: {5}}, [], {}))

    def test_a_heredoc_after_a_string_opens(self):
        path = self.script('#!/bin/bash\ncat "<<A" <<B\nbody\nB\necho \'last\n\' <<C\nbody\nC\n')
        self.assertEqual(shell_coverage.scan(path), ({2: {2}, 5: {5, 6}}, [3, 7], {2: "<<'B'", 6: "<<'C'"}))

    def test_a_heredoc_inside_a_string_continued_from_the_line_before_opens_nothing(self):
        path = self.script("#!/bin/bash\necho 'a\n<<EOF b'\necho after\n")
        self.assertEqual(shell_coverage.scan(path), ({2: {2, 3}, 4: {4}}, [], {}))

    def test_a_substitution_in_double_quotes_ends_with_its_line(self):
        # scripts/install-edid.sh once ran its next lines into one command
        path = self.script("#!/bin/bash\nwords=\"$(tr '\"' '\\n' < \"$FILE\")\"\nkernelstub -a \"$parameters\"\n")
        self.assertEqual(shell_coverage.executable_lines(path), {2: {2}, 3: {3}})

    def test_a_string_inside_a_substitution_can_span_lines(self):
        path = self.script("#!/bin/bash\ncontent=\"$(awk -v state=\"$STATE\" '\n    { print }\n' \"$FILE\")\"\necho after\n")
        self.assertEqual(shell_coverage.executable_lines(path), {2: {2, 3, 4}, 5: {5}})

    def test_a_comment_ending_in_a_backslash_continues_nothing(self):
        path = self.script("#!/bin/bash\n# a note \\\necho hi\n")
        self.assertEqual(shell_coverage.executable_lines(path), {3: {3}})

    def test_a_trailing_comment_ending_in_a_backslash_continues_nothing(self):
        path = self.script("#!/bin/bash\necho hi # note \\\nrm -rf x\necho one \\\n    two\n")
        self.assertEqual(shell_coverage.executable_lines(path), {2: {2}, 3: {3}, 4: {4, 5}})

    def test_an_escaped_backslash_continues_nothing(self):
        path = self.script("#!/bin/bash\necho a\\\\\necho b\n")
        self.assertEqual(shell_coverage.executable_lines(path), {2: {2}, 3: {3}})

    def test_the_lines_of_a_closing_word_continued_belong_to_no_command(self):
        path = self.script('#!/bin/bash\nfor w in a; do\n    :\ndone > "a\nb"\ndone \\\n    > out\necho after\n')
        self.assertEqual(shell_coverage.executable_lines(path), {2: {2}, 3: {3}, 8: {8}})

    def test_a_string_continued_inside_a_structure_line_is_not_a_command(self):
        path = self.script("#!/bin/bash\n'\nfi\n")
        self.assertEqual(shell_coverage.executable_lines(path), {2: {2, 3}})


class TracedClosingLinesTest(unittest.TestCase):
    # Redirections of standard output only: one of standard error would take the trace with it
    SOURCE = (
        "printf 'a\\n' > files\n"
        "while read -r word; do\n    : \"$word\"\ndone < files\n"
        "{\n    : brace\n} > out\n"
        "if true; then\n    : if\nfi >> out\n"
        "case a in\n    a) : case ;;\nesac > out\n"
        "while read -r word; do\n    : \"$word\"\ndone < <(printf 'x\\n')\n"
        "for word in a; do\n    : \"$word\"\ndone | cat > out\n"
        "for word in a; do\n    : \"$word\"\ndone > \"$(echo out)\"\n"
        "for word in a; do\n    : \"$word\"\ndone &\n"
        "for word in a; do\n    : \"$word\"\ndone & wait\n"
        "if true; then\n    false\nfi || :\n"
        "for word in a; do\n    : \"$word\"\ndone >| out\n"
        "for word in a; do\n    : \"$word\"\ndone | {\n    cat\n}\n"
        "if true; then\n    false\nfi || (\n    : subshell\n)\n"
        # Each arm runs once: the lines of the patterns are not traced even then
        "for value in b on c; do\n    case \"$value\" in\n        a | b)\n            : spaced\n            ;;\n"
        "        on) # note\n            : on\n            ;;\n        *) ;;\n    esac\ndone\n"
    )
    # The command lines of SOURCE at the top level
    COUNTED = [
        *(1, 2, 3, 6, 8, 9, 11, 12, 14, 15, 17, 18, 19, 20, 21, 23, 24, 26, 27, 28, 29, 30, 31, 32, 33),
        *(35, 36, 38, 40, 41, 43, 45, 46, 48, 51),
    ]

    def traced_and_counted(self, source):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        script = folder / "script.sh"
        script.write_text(source)
        # A short name in the trace: bash 3.2 cuts a long PS4, as the path of a temporary folder
        environment = {"PATH": "/usr/bin:/bin", "PS4": "+@@script.sh:${LINENO}@@ "}
        run = subprocess.run(["bash", "-x", str(script)], cwd=folder, env=environment, capture_output=True, text=True)

        traced = {line for path, line in shell_coverage.traced_lines(run.stderr)}
        return traced, sorted(shell_coverage.executable_lines(script))

    def test_every_counted_line_of_closing_words_is_traced_by_bash_at_the_top_level(self):
        traced, counted = self.traced_and_counted(self.SOURCE)

        self.assertEqual(counted, self.COUNTED)
        self.assertEqual(sorted(set(counted) - traced), [])

    def test_every_counted_line_is_traced_by_bash_inside_either_kind_of_function(self):
        body = "".join(f"    {line}\n" for line in self.SOURCE.splitlines())
        call = len(self.SOURCE.splitlines()) + 3
        for header, closing in (("f() {", "}"), ("f() (", ")")):
            with self.subTest(header=header):
                traced, counted = self.traced_and_counted(f"{header}\n{body}{closing}\nf\n")

                self.assertEqual(counted, [number + 1 for number in self.COUNTED] + [call])
                self.assertEqual(sorted(set(counted) - traced), [])


class HitsTest(unittest.TestCase):
    def test_reads_the_traced_lines_of_each_script(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        trace = folder / "trace"
        trace.write_text(f"+@@{folder}/first.sh:3@@ echo\n++@@{folder}/first.sh:5@@ true\nnoise\n+@@{folder}/second.sh:1@@ x\n")

        found = shell_coverage.hits(trace)

        self.assertEqual(found, {str((folder / "first.sh").resolve()): {3, 5}, str((folder / "second.sh").resolve()): {1}})

    def test_reads_every_marker_of_a_line_where_a_background_job_wrote_too(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        trace = folder / "trace"
        trace.write_text(f"+@@{folder}/a.sh:1@@ +@@{folder}/a.sh:6@@ for word in waita +@@{folder}/b.sh:2@@ : a\n@@{folder}/a.sh:9@@ x\n")

        found = shell_coverage.hits(trace)

        self.assertEqual(found, {str((folder / "a.sh").resolve()): {1, 6}, str((folder / "b.sh").resolve()): {2}})

    def test_a_marker_does_not_reach_across_lines(self):
        self.assertEqual(shell_coverage.traced_lines("+@@a\nb.sh:3@@ x\n+@@c.sh:4@@ y"), [("c.sh", 4)])

    def test_a_cut_marker_does_not_swallow_the_next_one(self):
        self.assertEqual(shell_coverage.traced_lines("+@@a.sh +@@b.sh:3@@ x"), [("b.sh", 3)])

    def test_bytes_that_are_not_text_do_not_stop_the_reading(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        trace = folder / "trace"
        trace.write_bytes(f"+@@{folder}/first.sh:3@@ echo \xff\n".encode("latin-1"))

        self.assertEqual(shell_coverage.hits(trace), {str((folder / "first.sh").resolve()): {3}})


class MainTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.script = self.folder / "script.sh"
        self.script.write_text("#!/bin/bash\necho one\necho two\n")
        self.trace = self.folder / "trace"

    def run_main(self, command_line_arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = shell_coverage.main(command_line_arguments)

        return code, output.getvalue().splitlines()

    def test_full_coverage(self):
        self.trace.write_text(f"+@@{self.script}:2@@ echo one\n+@@{self.script}:3@@ echo two\n")

        code, lines = self.run_main([str(self.trace), str(self.script)])

        self.assertEqual(code, 0)
        self.assertEqual(lines, ["script.sh: 2/2 lines", "TOTAL: 2/2 lines (100.0%)"])

    def test_missing_lines_are_listed_and_fail(self):
        self.trace.write_text(f"+@@{self.script}:2@@ echo one\n")

        code, lines = self.run_main([str(self.trace), str(self.script)])

        self.assertEqual(code, 1)
        self.assertEqual(lines, ["script.sh: 1/2 lines", "   3: echo two", "TOTAL: 1/2 lines (50.0%)"])

    def test_a_single_line_script(self):
        self.script.write_text("echo one\n")
        self.trace.write_text(f"+@@{self.script}:1@@ echo one\n")

        code, lines = self.run_main([str(self.trace), str(self.script)])

        self.assertEqual(code, 0)
        self.assertEqual(lines, ["script.sh: 1/1 lines", "TOTAL: 1/1 lines (100.0%)"])

    def test_no_scripts(self):
        self.trace.write_text("")

        code, lines = self.run_main([str(self.trace)])

        self.assertEqual(code, 0)
        self.assertEqual(lines, ["TOTAL: 0/0 lines (0.0%)"])

    def test_runs_as_a_script(self):
        self.trace.write_text(f"+@@{self.script}:2@@ echo one\n")
        command_line_arguments = ["shell_coverage.py", str(self.trace), str(self.script)]

        with mock.patch.object(sys, "argv", command_line_arguments), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                runpy.run_path(str(ROOT / "tests" / "shell" / "shell_coverage.py"), run_name="__main__")

        self.assertEqual(raised.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
