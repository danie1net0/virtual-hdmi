"""The GitHub workflow that creates the release of a tag: its script runs as it is, with git and gh
replaced, since some images of the CI have neither."""

import os
import re
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
SCRIPT = re.compile(r"^        run: \|\n((?: {10}.*\n|\n)+)", re.MULTILINE)
CHANGELOG = """\
# Changelog

Each section is a release.

## v1.1.0 (2027-01-02)

- A change that goes on
  in the next line
  and in one more.
- Another change.

## v1.0.0 (2027-01-01)

First release.

## v0.9.0 (2026-12-31)

"""


class GitHubReleaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.checkout = Path(folder.name) / "checkout"
        self.checkout.mkdir()
        (self.checkout / "CHANGELOG.md").write_text(CHANGELOG)
        self.commands = Path(folder.name) / "commands"
        self.commands.mkdir()
        self.calls = Path(folder.name) / "calls"
        self.calls.write_text("")
        self.replace_command("git")
        self.replace_command("gh")

    def replace_command(self, name):
        path = self.commands / name
        path.write_text(f'#!/bin/sh\necho "{name} $*" >> "{self.calls}"\n')
        path.chmod(stat.S_IRWXU)

    def release(self, tag):
        """Runs the script of the workflow for tag, with the options GitHub gives to bash."""
        (script,) = SCRIPT.findall(WORKFLOW.read_text())
        return subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", textwrap.dedent(script)],
            cwd=self.checkout,
            env={**os.environ, "PATH": f"{self.commands}:{os.environ['PATH']}", "GITHUB_REF_NAME": tag},
            capture_output=True,
            text=True,
        )

    def test_the_release_has_the_archive_of_the_tag(self):
        result = self.release("v1.1.0")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.calls.read_text().splitlines(),
            [
                "git archive --format=tar.gz --prefix=virtual-monitor-v1.1.0/"
                " --output=virtual-monitor-v1.1.0.tar.gz HEAD",
                "gh release create v1.1.0 virtual-monitor-v1.1.0.tar.gz --verify-tag --title v1.1.0"
                " --notes-file release-notes.md",
            ],
        )

    def test_the_notes_are_the_section_of_the_tag_and_how_to_install(self):
        self.release("v1.1.0")

        self.assertEqual(
            (self.checkout / "release-notes.md").read_text().strip().splitlines(),
            [
                "- A change that goes on in the next line and in one more.",
                "- Another change.",
                "",
                "## Install",
                "",
                "Download `virtual-monitor-v1.1.0.tar.gz` below, then:",
                "",
                "```bash",
                "tar -xzf virtual-monitor-v1.1.0.tar.gz",
                "bash virtual-monitor-v1.1.0/install.sh",
                "```",
                "",
                "Run it without sudo.",
            ],
        )

    def test_a_tag_with_no_changes_listed_gets_no_release(self):
        for tag in ("v0.9.0", "v9.9.9"):
            with self.subTest(tag=tag):
                self.assertNotEqual(self.release(tag).returncode, 0)
                self.assertNotIn("gh ", self.calls.read_text())


if __name__ == "__main__":
    unittest.main()
