"""Shell scripts must run on macOS bash 3.2 with BSD tools, which CI no longer runs.

CI runs the shell tests on bash 3.2 in the bash:3.2 image (Alpine, BusyBox tools) and on bash 5 with
GNU tools, never with the BSD ones, so this test catches what only macOS or bash 4 would show:
GNU-only options and bash 4 features.
"""

import re
import tempfile
import unittest
from pathlib import Path

from tests.test_flow_rules import ROOT, SHELL, SHELL_COMMENT

FORBIDDEN = (
    (re.compile(r"\bsed\b[^;|&]*\s-\w*i"), "sed -i (BSD sed needs a suffix)"),
    (re.compile(r"\binstall\b[^;|&]*\s-\w*D"), "install -D (GNU only)"),
    (re.compile(r"\b(declare|local|typeset)\s+-\w*A"), "associative array (bash 4)"),
    (re.compile(r"\b(mapfile|readarray)\b"), "mapfile/readarray (bash 4)"),
    (re.compile(r"\$\{\w+[,^]"), "case conversion (bash 4)"),
    (re.compile(r"\b(declare|local|typeset)\s+-\w*[lu]\b"), "declare -l or -u (bash 4)"),
    (re.compile(r"\{\w+\}[<>]"), "exec {name}> descriptor (bash 4.1)"),
    (re.compile(r"\bread\b[^;|&]*\s-\w*N"), "read -N (bash 4.1)"),
    (re.compile(r"\bcoproc\b"), "coproc (bash 4)"),
    (re.compile(r"\{-?\d+\.\.-?\d+\.\."), "{first..last..step} (bash 4)"),
    (re.compile(r"\|&|&>>"), "|& or &>> (bash 4)"),
    (re.compile(r";;&|;&"), "case fall-through ;& or ;;& (bash 4)"),
    (re.compile(r"\b(declare|local|typeset)\s+-\w*n\b"), "name reference (bash 4.3)"),
    (re.compile(r"\$\{\w+@\w\}"), "${name@...} transformation (bash 4.4)"),
    (re.compile(r"\[\[\s+-v\s"), "[[ -v (bash 4.2)"),
    (re.compile(r"\b(declare|local|typeset)\s+-\w*g"), "declare -g (bash 4.2)"),
    (re.compile(r"\bwait\s+-\w*n"), "wait -n (bash 4.3)"),
    (re.compile(r"\$\{\w+\[-"), "negative array index (bash 4.3)"),
    (re.compile(r"\bshopt\s+-s\s+(globstar|lastpipe)"), "shopt globstar/lastpipe (bash 4)"),
    (re.compile(r"\bgrep\b[^;|&]*\s-\w*P"), "grep -P (GNU only)"),
    (re.compile(r"\bstat\b[^;|&]*\s-\w*c"), "stat -c (GNU only)"),
    (re.compile(r"\bdate\b[^;|&]*\s-\w*d"), "date -d (GNU only)"),
    (re.compile(r"\bsed\b[^;|&]*\s--in-place"), "sed --in-place (GNU only)"),
    (re.compile(r"\bsed\b[^;|&]*\\[+?]"), "\\+ or \\? in a sed regex (GNU only)"),
    (re.compile(r"\bsed\b[^;|&]*\\[|s]"), "\\| or \\s in a sed regex (GNU only)"),
    (re.compile(r"\bxargs\b[^;|&]*\s-\w*r"), "xargs -r (GNU only)"),
    (re.compile(r"\bsort\b[^;|&]*\s-\w*V"), "sort -V (GNU only)"),
    (re.compile(r"\bhead\b[^;|&]*\s-[nc]\s*-\d"), "head -n -N (GNU only)"),
    (re.compile(r"\bfind\b[^;|&]*\s-printf\b"), "find -printf (GNU only)"),
    (re.compile(r"\breadlink\b[^;|&]*\s-\w*f"), "readlink -f (GNU only)"),
)


def portability_problems(path):
    problems = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        code = SHELL_COMMENT.sub("", line)
        problems.extend(f"{number}: {reason}" for pattern, reason in FORBIDDEN if pattern.search(code))

    return problems


class ShellPortabilityTest(unittest.TestCase):
    def test_scripts_avoid_gnu_only_and_bash_4_features(self):
        for path in SHELL:
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertEqual(portability_problems(path), [])

    def test_detects_each_problem(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        sample = Path(temporary.name) / "sample.sh"
        sample.write_text(
            "sed -i 's/a/b/' file\n"
            "sed -n -i.bak 's/a/b/' file\n"
            "install -m 644 -D a b\n"
            "declare -A map\n"
            "local -rA map\n"
            "mapfile -t lines < file\n"
            'echo "${name,,} ${name^^}"\n'
            "make |& tee log; make &>> log\n"
            "case $a in a) ;& b) ;;& esac\n"
            "local -n reference=name\n"
            'echo "${name@Q}"\n'
            "[[ -v name ]] && declare -g name\n"
            "wait -n; echo \"${list[-1]}\"\n"
            "shopt -s globstar\n"
            "grep -P a file; stat -c %s file; date -d now\n"
            "[[ $# -eq 0 ]] || sed -i s/a/b/ file\n"
            'echo "${name^} ${name,}"; declare -l lower; local -u upper\n'
            "exec {descriptor}> file; read -N 1 key; coproc cat; echo {1..10..2}\n"
            "sed --in-place 's/a/b/' file; sed 's/a\\+/b/' file; sed 's/a\\?/b/' file\n"
            "xargs -r rm; sort -V file; head -n -1 file; find . -printf '%p'; readlink -f link\n"
            "sed 's/a\\|b/c/' file\n"
            "sed 's/\\s//' file\n"
            "# sed -i in a comment\n"
            "sed -n 's/a/b/p' file; install -m 644 a b; declare -a list; echo \"${#list} ${1##*/}\"\n"
        )

        self.assertEqual(
            portability_problems(sample),
            [
                "1: sed -i (BSD sed needs a suffix)",
                "2: sed -i (BSD sed needs a suffix)",
                "3: install -D (GNU only)",
                "4: associative array (bash 4)",
                "5: associative array (bash 4)",
                "6: mapfile/readarray (bash 4)",
                "7: case conversion (bash 4)",
                "8: |& or &>> (bash 4)",
                "9: case fall-through ;& or ;;& (bash 4)",
                "10: name reference (bash 4.3)",
                "11: ${name@...} transformation (bash 4.4)",
                "12: [[ -v (bash 4.2)",
                "12: declare -g (bash 4.2)",
                "13: wait -n (bash 4.3)",
                "13: negative array index (bash 4.3)",
                "14: shopt globstar/lastpipe (bash 4)",
                "15: grep -P (GNU only)",
                "15: stat -c (GNU only)",
                "15: date -d (GNU only)",
                "16: sed -i (BSD sed needs a suffix)",
                "17: case conversion (bash 4)",
                "17: declare -l or -u (bash 4)",
                "18: exec {name}> descriptor (bash 4.1)",
                "18: read -N (bash 4.1)",
                "18: coproc (bash 4)",
                "18: {first..last..step} (bash 4)",
                "19: sed --in-place (GNU only)",
                "19: \\+ or \\? in a sed regex (GNU only)",
                "20: xargs -r (GNU only)",
                "20: sort -V (GNU only)",
                "20: head -n -N (GNU only)",
                "20: find -printf (GNU only)",
                "20: readlink -f (GNU only)",
                "21: \\| or \\s in a sed regex (GNU only)",
                "22: \\| or \\s in a sed regex (GNU only)",
            ],
        )


if __name__ == "__main__":
    unittest.main()
