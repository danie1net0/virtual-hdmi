"""Tests of the tag of the images that tests/compositors/Dockerfile builds, one per session, for the
compositors job of .gitlab-ci.yml."""

import hashlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "tests" / "compositors"
# What an image is built from
SOURCES = ("Dockerfile", "install.sh")
TAG = re.compile(r'^  COMPOSITORS_IMAGE_TAG: "(\w+)"$', re.MULTILINE)


def image_tag():
    """The tag that names the images built from the sources as they are now."""
    digest = hashlib.sha256()
    for name in SOURCES:
        digest.update((FOLDER / name).read_bytes())

    return digest.hexdigest()[:12]


class ImageTagTest(unittest.TestCase):
    def test_the_tag_in_the_pipeline_is_the_one_of_the_sources(self):
        # The runner keeps the image it has under a tag, so what changes the image must change the tag
        expected = image_tag()
        hint = f"the Dockerfile or install.sh changed: set COMPOSITORS_IMAGE_TAG in .gitlab-ci.yml to {expected}"
        self.assertEqual(TAG.findall((ROOT / ".gitlab-ci.yml").read_text()), [expected], hint)


if __name__ == "__main__":
    unittest.main()
