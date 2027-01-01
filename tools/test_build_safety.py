#!/usr/bin/env python3
"""The site build refuses script links and will not empty a folder it did not make. Uses temporary folders only.

  python3 tools/test_build_safety.py
"""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "site"))
import build  # noqa: E402

SCRIPT_URLS = ("javascript:alert(1)", "JavaScript:alert(1)", " javascript:alert(1)", "java\nscript:alert(1)",
               "data:text/html,x", "vbscript:x", "file:///etc/passwd")


class LinkTest(unittest.TestCase):
    def test_schema_takes_web_addresses_only(self):
        source = {"title": "t", "source_type": "oem_web", "retrieved": "2026-12-31", "sha256": "0" * 64}
        def errors(url, use_jsonschema):
            wiki = {"sources": {"acme-x": {**source, "url": url}}, "docs": []}
            return [e for e in build.validate_schema(wiki, use_jsonschema) if "url" in e or "match" in e]
        for use_jsonschema in (True, False):
            self.assertEqual(errors("https://example.com/a.pdf", use_jsonschema), [])
            for url in SCRIPT_URLS + ("//example.com", "https:///x"):
                self.assertTrue(errors(url, use_jsonschema), (url, use_jsonschema))

    def test_every_address_in_the_schema_has_the_rule(self):
        def walk(o):
            if isinstance(o, dict):
                if o.get("format") == "uri":
                    yield o
                for v in o.values():
                    yield from walk(v)
            elif isinstance(o, list):
                for v in o:
                    yield from walk(v)
        fields = list(walk(build.load_yaml(build.SCHEMA)))
        self.assertGreater(len(fields), 10)
        for f in fields:
            self.assertTrue(f.get("pattern", "").startswith("^http"), f)

    def test_page_links(self):
        for url in SCRIPT_URLS:
            self.assertTrue(build.unsafe_links(f'<a class="src" href="{build.h(url)}">x</a>'), url)
            self.assertTrue(build.unsafe_links(f"<img src='{build.h(url)}'>"), url)
        ok = '<a href="https://example.com/a:b">x</a><a href="../a.html?x=b:c#d">y</a><a href="mailto:a@b.c">z</a><p>href: javascript:</p>'
        self.assertEqual(build.unsafe_links(ok), [])


class OutputFolderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()

    def test_only_our_own_or_empty_folders_may_be_emptied(self):
        self.assertIsNone(build.out_problem(self.dir / "new"))
        self.assertIsNone(build.out_problem(self.dir))
        (self.dir / "thesis.txt").write_text("keep me")
        self.assertIn("did not make", build.out_problem(self.dir))
        self.assertIn("is a file", build.out_problem(self.dir / "thesis.txt"))
        (self.dir / build.OUT_MARKER).write_text("")
        self.assertIsNone(build.out_problem(self.dir))

    def test_build_stops_and_leaves_the_files(self):
        keep = self.dir / "thesis.txt"
        keep.write_text("keep me")
        err = io.StringIO()
        with mock.patch.object(build, "load_wiki", side_effect=AssertionError("read the data first")), contextlib.redirect_stderr(err):
            self.assertEqual(build.main(["--out", str(self.dir)]), 1)
        self.assertIn("refused", err.getvalue())
        self.assertEqual([p.name for p in self.dir.iterdir()], ["thesis.txt"])
        self.assertEqual(keep.read_text(), "keep me")


if __name__ == "__main__":
    unittest.main()
