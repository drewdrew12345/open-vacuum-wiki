"""Offline rendering tests for private image credit lines."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "site"))
import build


class PrivateImageCredits(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)

    def test_hoover_illustration(self):
        path = ROOT / "data" / "images" / "manufacturer--hoover.yaml"
        images = yaml.safe_load(path.read_text(encoding="utf-8"))["images"]
        image, = [im for im in images if "1919" in im.get("title", "")]
        self.assertEqual(image["author"], "Unknown author")
        self.assertEqual(image["attribution"].count("Unknown author"), 1)

    def test_private_credit_fallback_and_demo_label(self):
        wiki = dict(models={}, known={}, recalls={}, part_listings={}, unrendered=[], images={})
        page = build.Html(wiki, self.out)
        image = dict(kind="commons", image_type="photo", file="img/commons/sample.jpg",
                     width=320, height=480, source_url="https://example.org/item", license="PD")
        with patch.object(build.features, "PUBLIC", False):
            caption = page._figure("brands/example.html", image, "thumb")
            self.assertIn(">Image source</a> (author unknown)", caption)
            demo = page._figure("brands/example.html", dict(image, license="unlicensed-demo"), "thumb")
            self.assertIn("Demo placeholder, not licensed", demo)
            self.assertNotIn("Our image record lists", demo)

    def test_commons_credit_is_private_and_scoped_to_one_image(self):
        photo = dict(kind="commons", image_type="photo", file="img/commons/a.jpg", title="File:A & B.jpg",
                     author="A. Artist & Co.", depicts="A canister", width=300, height=480,
                     source_url="https://commons.wikimedia.org/wiki/File:A_%26_B.jpg", license="CC-BY-SA-4.0",
                     license_url="https://creativecommons.org/licenses/by-sa/4.0/", modified="Resized <copy>")
        illustration = dict(photo, image_type="illustration", file="img/commons/b.jpg", title="File:Drawing.jpg",
                            source_url="https://commons.wikimedia.org/wiki/File:Drawing.jpg", license="PD",
                            license_url=None, author="Unknown author", depicts="An illustration")
        wiki = dict(models={}, known={}, recalls={}, part_listings={}, unrendered=[],
                    images={("brand", "example"): [photo, illustration]})
        page = build.Html(wiki, self.out)
        with patch.object(build.features, "PUBLIC", False):
            lead = page.images_block("brands/example.html", "brand", "example")
            for caption, image in [(lead, photo), (page._gallery, illustration)]:
                self.assertIn(image["source_url"], caption)
                self.assertIn("Resized &lt;copy&gt;", caption)
                self.assertIn("Commercial reuse has not been verified.", caption)
                self.assertNotRegex(caption, r"""rel=["'][^"']*\blicense\b""")
            for text in ("A &amp; B.jpg", "A. Artist &amp; Co.", photo["license_url"], "CC BY-SA 4.0"):
                self.assertIn(text, lead)
                self.assertNotIn(text, page._gallery)
            self.assertIn("Drawing.jpg</a> (author unknown)", page._gallery)
            self.assertIn("Our image record lists “Public domain”", page._gallery)

    def test_patent_credit_is_private_even_with_a_public_domain_tag(self):
        drawing = dict(kind="patent", image_type="patent_drawing", file="img/patents/example.jpg",
                       width=300, height=480, license="PD", license_note="unverified assertion",
                       author="A. Smith (assignee: A & B)", depicts="US 123 (A. Smith, 1990-02-03), sheet 4",
                       modified="Trimmed <edges>", source_url="https://example.org/123")
        wiki = dict(models={}, known={}, recalls={}, part_listings={}, unrendered=[],
                    images={("brand", "example"): [drawing]})
        renderer = build.Html(wiki, self.out)
        with patch.object(build.features, "PUBLIC", False):
            self.assertFalse(renderer.images_block("brands/example.html", "brand", "example"))
            caption = renderer._gallery.split("<figcaption>", 1)[1].split("</figcaption>", 1)[0]
            for item in ("US 123", "A. Smith (assignee: A &amp; B)", "1990-02-03", "sheet 4",
                         "Trimmed &lt;edges&gt;", drawing["source_url"], "Commercial reuse has not been verified"):
                self.assertIn(item, caption)
            self.assertEqual(caption.count("A. Smith"), 1)
            self.assertNotIn("Public domain", caption)
            self.assertNotIn(drawing["license_note"], caption)
            other = dict(drawing, author="A. Jones", depicts="US 456, sheet 1")
            self.assertIn("A. Jones", renderer._figure("brands/example.html", other, "thumb"))


if __name__ == "__main__":
    unittest.main()
