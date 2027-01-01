"""Offline tests. All writes go to a temporary store."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import import_oem_pdf as pdf


URL = "https://support.roborock.com/hc/en-us/article_attachments/48332637810457"
BODY = b"%PDF-1.4\nfixture\n%%EOF\n"
SHA = hashlib.sha256(BODY).hexdigest()


class ImportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "by-sha256"
        self.folder.mkdir()
        self.dest = self.folder / SHA

    def test_allowed_paths(self):
        for url in (URL, "https://gl-files.roborock.com/product/center/images/v69660d59068cb.pdf",
                    "https://media.miele.com/downloads/n-/us/FS_11181020_USE_US-en-US.pdf"):
            host, path = pdf.source(url)
            self.assertEqual("https://" + host + path, url)

    @patch.object(pdf, "fetch")
    def test_named_manual_requires_exact_url_and_digest(self, fetch):
        url = "https://gl-files.roborock.com/product/center/manuals/Roborock%20Qrevo%202%20Pro%20FCC%20User%20Manual.vum9ib3jvy2.pdf"
        digest = "f96c9f049a267eca96f8892e6f0a0ce76ce5c0298a9ecc12f11d32b4adf50e78"
        for altered in (url.replace("Pro", "Pro%20Set"), url.replace("%20", " "),
                        url.replace("gl-files.", "support."), url + "?next", url + "#"):
            with self.assertRaises(ValueError):
                pdf.ingest(altered, digest, self.root)
        with self.assertRaises(ValueError):
            pdf.ingest(url, SHA, self.root)
        fetch.assert_not_called()

        # Even an approved pair must pass the regular downloaded-byte check.
        fetch.return_value = BODY
        with self.assertRaisesRegex(ValueError, "Downloaded bytes differ"):
            pdf.ingest(url, digest, self.root)
        fetch.assert_called_once_with("gl-files.roborock.com", url.removeprefix("https://gl-files.roborock.com"))
        self.assertEqual(list(self.folder.iterdir()), [])

    @patch.object(pdf, "fetch")
    def test_reject_other_inputs_before_network(self, fetch):
        for url in (URL.replace("https:", "http:"), URL + "?next=abc", URL + "#",
                    URL.replace(".com", ".com.example"), URL.replace(".com", ".com@localhost"),
                    URL.replace(".com", ".com:443"), URL + "/../1", URL + "\n", URL + "%20"):
            with self.assertRaises(ValueError):
                pdf.ingest(url, SHA, self.root)
        for bad in ("../file", "a" * 63, "a" * 65, SHA + "\n"):
            with self.assertRaises(ValueError):
                pdf.ingest(URL, bad, self.root)
        with self.assertRaises(ValueError):
            pdf.ingest(URL, SHA, self.root / "missing")
        fetch.assert_not_called()

    @patch.object(pdf.crawl.Crawler, "check", side_effect=pdf.crawl.Disallowed("robots.txt"))
    @patch.object(pdf.http.client, "HTTPSConnection")
    def test_robots_refusal_stops_before_the_request(self, connection, check):
        with self.assertRaises(pdf.crawl.Disallowed):
            pdf.ingest(URL, SHA, self.root)
        check.assert_called_once_with(URL)
        connection.assert_not_called()

    @patch.object(pdf.crawl.Crawler, "check")
    @patch.object(pdf.http.client, "HTTPSConnection")
    def test_redirect_never_followed(self, connection, check):
        reply = connection.return_value.getresponse.return_value
        reply.status = 302
        with self.assertRaises(ValueError):
            pdf.ingest(URL, SHA, self.root)
        connection.return_value.request.assert_called_once()
        reply.read.assert_not_called()
        connection.return_value.close.assert_called_once()

    @patch.object(pdf, "fetch")
    def test_reject_changed_or_invalid_bytes(self, fetch):
        for body, digest in [(BODY, "0" * 64), (b"blocked", None), (BODY[:-8], None)]:
            fetch.return_value = body
            with self.assertRaises(ValueError):
                pdf.ingest(URL, digest or hashlib.sha256(body).hexdigest(), self.root)
        fetch.return_value = BODY
        with patch.object(pdf, "LIMIT", 4), self.assertRaises(ValueError):
            pdf.ingest(URL, SHA, self.root)
        self.assertFalse(self.dest.exists())

    @patch.object(pdf, "fetch", return_value=BODY)
    def test_idempotent_no_overwrite(self, fetch):
        self.assertTrue(pdf.ingest(URL, SHA, self.root))
        self.assertEqual(self.dest.read_bytes(), BODY)
        inode = self.dest.stat().st_ino
        self.assertFalse(pdf.ingest(URL, SHA, self.root))
        self.assertEqual(self.dest.stat().st_ino, inode)
        self.dest.write_bytes(b"different")
        with self.assertRaises(ValueError):
            pdf.ingest(URL, SHA, self.root)
        self.assertEqual(self.dest.read_bytes(), b"different")


if __name__ == "__main__":
    unittest.main()
