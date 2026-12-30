"""The project page in site/: both languages say the same, links to it and in it work and CI publishes all of it."""

import re
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
ADDRESS = "https://danie1net0.gitlab.io/virtual-hdmi/"
ENGLISH = SITE / "index.html"
PORTUGUESE = SITE / "pt-BR" / "index.html"
FILE_ATTRIBUTES = ("href", "src", "srcset")


class Page(HTMLParser):
    """What the tests compare of a page: its elements, the files and pages it points to and its commands."""

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.elements = []
        self.targets = []
        self.addresses = []
        self.identifiers = set()
        self.alternates = {}
        self.canonical = None
        self.commands = []
        self.inside_command = False
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        self.elements.append((tag, attributes.get("id"), attributes.get("class")))
        self.identifiers.add(attributes.get("id"))
        self.targets += [attributes[name] for name in FILE_ATTRIBUTES if name in attributes]
        self.addresses += [value for value in attributes.values() if value and value.startswith(ADDRESS)]

        if attributes.get("rel") == "canonical":
            self.canonical = attributes["href"]

        if attributes.get("rel") == "alternate":
            self.alternates[attributes["hreflang"]] = attributes["href"]

        if tag == "pre":
            self.inside_command = True

    def handle_endtag(self, tag):
        if tag == "pre":
            self.inside_command = False

    def handle_data(self, data):
        if self.inside_command:
            self.commands += data.splitlines()

    def local_targets(self):
        return [target for target in self.targets if not target.startswith("https://")]

    def sections(self):
        return [target[1:] for target in self.targets if target.startswith("#")]


def pages():
    return [Page(ENGLISH), Page(PORTUGUESE)]


class LanguagesTest(unittest.TestCase):
    def test_both_pages_have_the_same_elements(self):
        english, portuguese = pages()

        self.assertEqual(english.elements, portuguese.elements)

    def test_both_pages_give_the_same_commands(self):
        english, portuguese = pages()

        self.assertIn("virtual-monitor --install-edid", english.commands)
        self.assertEqual(english.commands, portuguese.commands)

    def test_each_page_names_itself_and_the_other(self):
        for page, address in zip(pages(), (ADDRESS, f"{ADDRESS}pt-BR/")):
            with self.subTest(page=address):
                self.assertEqual(page.canonical, address)
                self.assertEqual(
                    page.alternates,
                    {"en": ADDRESS, "pt-BR": f"{ADDRESS}pt-BR/", "x-default": ADDRESS},
                )


class SectionsTest(unittest.TestCase):
    def test_every_link_to_a_section_leads_to_one_of_the_page(self):
        for page in pages():
            self.assertIn("setup", page.sections())
            for section in page.sections():
                with self.subTest(page=page.path, section=section):
                    self.assertIn(section, page.identifiers)


class CommandsTest(unittest.TestCase):
    def test_every_command_is_in_the_readme(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")

        for command in Page(ENGLISH).commands:
            with self.subTest(command=command):
                self.assertIn(command, readme)


class ReadmeLinksTest(unittest.TestCase):
    def test_each_readme_links_to_the_page_in_its_language(self):
        for name, address in (("README.md", ADDRESS), ("README.pt-BR.md", f"{ADDRESS}pt-BR/")):
            with self.subTest(readme=name):
                self.assertEqual(Page(ROOT / name).addresses, [address])


class PublishedFilesTest(unittest.TestCase):
    def setUp(self):
        """Runs the copy of the pages job in .gitlab-ci.yml, as CI does."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.public = Path(folder.name).resolve() / "public"
        pipeline_configuration = (ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8")
        command = re.search(r"^\s+- (cp .*) public$", pipeline_configuration, re.MULTILINE).group(1)
        subprocess.run(["sh", "-c", f'{command} "$0"', str(self.public)], cwd=ROOT, check=True)

    def published(self, target, source):
        """The published file that `target` leads to from the file `source` of site/."""
        file = (self.public / source.relative_to(SITE)).parent / target.partition("#")[0]

        if file.is_dir():
            return file / "index.html"

        return file

    def test_every_local_link_of_a_page_leads_to_a_published_file(self):
        for page in pages():
            for target in page.local_targets():
                with self.subTest(page=page.path, target=target):
                    self.assertTrue(self.published(target, page.path).is_file())

    def test_every_address_of_the_page_itself_leads_to_a_published_file(self):
        for page in pages():
            self.assertIn(f"{ADDRESS}assets/social-preview.png", page.addresses)
            for address in page.addresses:
                with self.subTest(page=page.path, address=address):
                    self.assertTrue(self.published(address[len(ADDRESS):], ENGLISH).is_file())

    def test_every_file_of_the_style_sheet_is_published(self):
        style = SITE / "style.css"
        targets = re.findall(r'url\("([^"]+)"\)', style.read_text(encoding="utf-8"))

        self.assertIn("cantarell.woff2", targets)
        for target in targets:
            with self.subTest(target=target):
                self.assertTrue(self.published(target, style).is_file())

    def test_the_published_copy_has_files_and_no_links(self):
        self.assertEqual([path for path in self.public.rglob("*") if path.is_symlink()], [])


if __name__ == "__main__":
    unittest.main()
