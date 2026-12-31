#!/usr/bin/env python3
"""Evidence bytes land in $EVIDENCE_DIR/by-sha256 when that directory is set.

  python3 tools/test_evidence_store.py
"""
import errno, hashlib, io, os, shutil, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import add_model
import crawl
import evidence
import fetch
import promote
import sources


def _sha(body):
    return hashlib.sha256(body).hexdigest()


class EvidenceStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vw-evidence-")
        self.ev = os.path.join(self.tmp, "evidence")
        self.cache = os.path.join(self.tmp, "cache", "crawl")
        self._env = os.environ.get("EVIDENCE_DIR")
        self._cache = crawl.CACHE
        self._root = sources.ROOT
        self._add_root = add_model.ROOT
        evidence._warned = False
        os.environ.pop("EVIDENCE_DIR", None)

    def tearDown(self):
        crawl.CACHE = self._cache
        sources.ROOT = self._root
        add_model.ROOT = self._add_root
        if self._env is None:
            os.environ.pop("EVIDENCE_DIR", None)
        else:
            os.environ["EVIDENCE_DIR"] = self._env
        evidence._warned = False
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _dest(self, body):
        return os.path.join(self.ev, "by-sha256", _sha(body))

    def _use_store(self):
        os.makedirs(self.ev, exist_ok=True)
        os.environ["EVIDENCE_DIR"] = self.ev

    def test_unset_warns_and_writes_nothing(self):
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            self.assertIsNone(evidence.store_evidence(b"hello"))
            evidence.require_evidence(_sha(b"hello"))
        self.assertIn("EVIDENCE_DIR is unset", err.getvalue())
        self.assertEqual(err.getvalue().count("EVIDENCE_DIR is unset"), 1)
        self.assertFalse(os.path.isdir(self.ev))

    def test_write_is_atomic_and_keeps_a_matching_file(self):
        self._use_store()
        body = b"capture-bytes"
        sha = evidence.store_evidence(body)
        dest = self._dest(body)
        self.assertEqual(sha, _sha(body))
        self.assertEqual(open(dest, "rb").read(), body)
        names = os.listdir(os.path.dirname(dest))
        self.assertEqual(names, [sha])
        os.utime(dest, (1000, 1000))
        before = os.stat(dest).st_mtime_ns
        self.assertEqual(evidence.store_evidence(body), sha)
        self.assertEqual(os.stat(dest).st_mtime_ns, before)
        self.assertEqual(open(dest, "rb").read(), body)

    def test_mismatched_file_is_left_in_place(self):
        self._use_store()
        body = b"capture-bytes"
        dest = self._dest(body)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        open(dest, "wb").write(b"not-the-body")
        with self.assertRaises(SystemExit) as caught:
            evidence.store_evidence(body)
        self.assertIn("refused", str(caught.exception))
        self.assertEqual(open(dest, "rb").read(), b"not-the-body")
        self.assertEqual(os.listdir(os.path.dirname(dest)), [_sha(body)])

    def test_missing_evidence_dir_is_refused_and_not_created(self):
        missing = os.path.join(self.tmp, "not-mounted")
        os.environ["EVIDENCE_DIR"] = missing
        self.assertFalse(os.path.exists(missing))
        for call in (
            lambda: evidence.store_evidence(b"capture-bytes"),
            lambda: evidence.require_evidence(_sha(b"capture-bytes")),
        ):
            with self.assertRaises(SystemExit) as caught:
                call()
            self.assertIn("does not exist", str(caught.exception))
            self.assertIn(missing, str(caught.exception))
            self.assertIn("not creating it", str(caught.exception))
            self.assertFalse(os.path.exists(missing))

    def test_link_eperm_renames_into_place(self):
        self._use_store()
        for err in (errno.EPERM, errno.ENOTSUP, errno.EXDEV, errno.EMLINK):
            body = ("capture-%s" % err).encode()
            with self.subTest(errno=err):
                with mock.patch("os.link", side_effect=OSError(err, "link refused")):
                    sha = evidence.store_evidence(body)
                dest = self._dest(body)
                self.assertEqual(sha, _sha(body))
                self.assertEqual(open(dest, "rb").read(), body)
                names = os.listdir(os.path.dirname(dest))
                self.assertIn(sha, names)
                self.assertFalse(any(name.startswith(".") for name in names))

    def test_link_eperm_keeps_a_matching_file_and_drops_the_temp(self):
        self._use_store()
        body = b"capture-bytes"
        dest = self._dest(body)
        os.makedirs(os.path.dirname(dest), exist_ok=True)

        def link_publishes_then_refuses(src, dst):
            with open(dst, "wb") as f:
                f.write(body)
            raise PermissionError(errno.EPERM, "Operation not permitted")

        with mock.patch("os.link", side_effect=link_publishes_then_refuses):
            with mock.patch("os.rename", side_effect=AssertionError("rename")):
                sha = evidence.store_evidence(body)
        self.assertEqual(sha, _sha(body))
        self.assertEqual(open(dest, "rb").read(), body)
        self.assertEqual(os.listdir(os.path.dirname(dest)), [_sha(body)])

    def test_link_eperm_refuses_a_mismatched_file_already_there(self):
        self._use_store()
        body = b"capture-bytes"
        dest = self._dest(body)
        os.makedirs(os.path.dirname(dest), exist_ok=True)

        def link_publishes_wrong_then_refuses(src, dst):
            with open(dst, "wb") as f:
                f.write(b"not-the-body")
            raise PermissionError(errno.EPERM, "Operation not permitted")

        with mock.patch("os.link", side_effect=link_publishes_wrong_then_refuses):
            with mock.patch("os.rename", side_effect=AssertionError("rename")):
                with self.assertRaises(SystemExit) as caught:
                    evidence.store_evidence(body)
        self.assertIn("refused", str(caught.exception))
        self.assertEqual(open(dest, "rb").read(), b"not-the-body")
        self.assertEqual(os.listdir(os.path.dirname(dest)), [_sha(body)])

    def test_rename_readback_mismatch_raises(self):
        self._use_store()
        body = b"capture-bytes"
        dest = self._dest(body)

        def wrong_hash(path):
            return "f" * 64

        with mock.patch("os.link", side_effect=PermissionError(errno.EPERM, "Operation not permitted")):
            with mock.patch.object(evidence, "_hash_file", wrong_hash):
                with self.assertRaises(SystemExit) as caught:
                    evidence.store_evidence(body)
        self.assertIn("after rename", str(caught.exception))
        self.assertIn(dest, str(caught.exception))
        self.assertIn("f" * 64, str(caught.exception))
        self.assertEqual(os.listdir(os.path.dirname(dest)), [_sha(body)])

    def test_other_link_errors_are_not_renamed(self):
        self._use_store()
        body = b"do-not-rename"

        with mock.patch("os.link", side_effect=OSError(errno.EACCES, "Permission denied")):
            with mock.patch("os.rename", side_effect=AssertionError("rename")):
                with self.assertRaises(OSError) as caught:
                    evidence.store_evidence(body)
        self.assertEqual(caught.exception.errno, errno.EACCES)
        self.assertFalse(os.path.exists(self._dest(body)))
        self.assertEqual(os.listdir(os.path.join(self.ev, "by-sha256")), [])

    def test_require_refuses_a_missing_or_wrong_file(self):
        self._use_store()
        sha = _sha(b"capture-bytes")
        with self.assertRaises(SystemExit) as missing:
            evidence.require_evidence(sha)
        self.assertIn(sha, str(missing.exception))
        self.assertIn("refused", str(missing.exception))
        os.makedirs(os.path.join(self.ev, "by-sha256"), exist_ok=True)
        open(os.path.join(self.ev, "by-sha256", sha), "wb").write(b"other")
        with self.assertRaises(SystemExit) as wrong:
            evidence.require_evidence(sha)
        self.assertIn("not the registered sha256", str(wrong.exception))
        os.remove(os.path.join(self.ev, "by-sha256", sha))
        evidence.store_evidence(b"capture-bytes")
        evidence.require_evidence(sha)

    def test_crawl_store_and_cache_hit_and_robots_cache(self):
        self._use_store()
        crawl.CACHE = self.cache
        cr = crawl.Crawler()
        url = "https://example.test/product/one"
        body = b"<p>One</p>"
        cr._store(url, 200, body, {"Content-Type": "text/html"}, url)
        self.assertEqual(open(self._dest(body), "rb").read(), body)

        # A cache file written without _store is still copied when the cache is read.
        url2 = "https://example.test/product/two"
        body2 = b"<p>Two</p>"
        cp = cr._cache_path(crawl.to_uri(url2))
        open(cp + ".body", "wb").write(body2)
        open(cp + ".json", "w").write(
            '{"url": "%s", "status": 200, "sha256": "%s"}' % (url2, _sha(body2))
        )
        meta, got = cr.cached(url2)
        self.assertEqual(got, body2)
        self.assertEqual(meta["status"], 200)
        self.assertEqual(open(self._dest(body2), "rb").read(), body2)

        robots = b"User-agent: *\nAllow: /\n"
        robots_url = "https://example.test/robots.txt"
        rp = cr._cache_path(robots_url)
        open(rp + ".body", "wb").write(robots)
        open(rp + ".json", "w").write('{"url": "%s", "status": 200}' % robots_url)
        rb = cr.robots_for("https", "example.test")
        self.assertEqual(rb["mode"], "rules")
        self.assertEqual(open(self._dest(robots), "rb").read(), robots)

    def test_fetch_download_stores_the_body(self):
        self._use_store()
        body = b"manual-bytes"

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return body

        dest = os.path.join(self.tmp, "cache", "pdf", "acme-manual.pdf")
        with mock.patch("urllib.request.urlopen", return_value=Resp()):
            got = fetch.download("https://example.test/manual.pdf", dest)
        self.assertEqual(got, body)
        self.assertEqual(open(dest, "rb").read(), body)
        self.assertEqual(open(self._dest(body), "rb").read(), body)

    def test_fetch_save_refuses_without_bytes_and_appends_with_them(self):
        self._use_store()
        root = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(root, "data", "models", "acme"))
        sources.ROOT = root
        body = b"registered-manual"
        sha = _sha(body)
        entry = {
            "url": "https://example.test/manual.pdf",
            "title": "Manual",
            "publisher": "Acme",
            "source_type": "oem_manual",
            "retrieved": "2026-12-04",
            "sha256": sha,
            "pages": 1,
            "text_extractable": True,
            "covers_models": [],
        }
        with self.assertRaises(SystemExit) as caught:
            fetch.save({"acme-manual": entry})
        self.assertIn("refused", str(caught.exception))
        self.assertIn(sha, str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(root, "data", "sources", "acme.yaml")))
        evidence.store_evidence(body)
        fetch.save({"acme-manual": entry})
        reg = sources.load_sources(root, include_auto=False)
        self.assertEqual(reg["acme-manual"]["sha256"], sha)
        # An unchanged entry is not appended again and does not need the file rechecked.
        os.remove(self._dest(body))
        fetch.save({"acme-manual": entry})
        self.assertEqual(sources.load_sources(root, include_auto=False)["acme-manual"]["sha256"], sha)

    def test_fetch_save_unchanged_when_evidence_dir_unset(self):
        root = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(root, "data", "models", "acme"))
        sources.ROOT = root
        body = b"registered-manual"
        entry = {
            "url": "https://example.test/manual.pdf",
            "title": "Manual",
            "publisher": "Acme",
            "source_type": "oem_manual",
            "retrieved": "2026-12-04",
            "sha256": _sha(body),
            "pages": 1,
            "text_extractable": True,
            "covers_models": [],
        }
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            fetch.save({"acme-manual": entry})
        self.assertIn("EVIDENCE_DIR is unset", err.getvalue())
        self.assertEqual(sources.load_sources(root, include_auto=False)["acme-manual"]["url"], entry["url"])
        self.assertFalse(os.path.isdir(self.ev))

    def test_add_model_refuses_until_the_bytes_are_stored(self):
        root = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(root, "tools"))
        os.makedirs(os.path.join(root, "models", "acme"))
        open(os.path.join(root, "tools", "crawl_brands.yaml"), "w").write(
            "acme:\n  name: Acme\n  hosts: [acme.example]\n"
        )
        open(os.path.join(root, "sources.yaml"), "w").write("{}\n")
        add_model.ROOT = root
        url = "https://acme.example/product/zx-100/"
        body = b"<title>Acme ZX-100</title>"
        self._use_store()
        with self.assertRaises(SystemExit) as caught:
            add_model.register_auto("acme", url, "Acme ZX-100", {"retrieved": "2026-12-04"}, body)
        self.assertIn("refused", str(caught.exception))
        auto = os.path.join(root, "data", "sources-auto", "acme.yaml")
        self.assertFalse(os.path.exists(auto))
        # A dry run does not append, so a missing file does not refuse it.
        sid = add_model.register_auto("acme", url, "Acme ZX-100", {"retrieved": "2026-12-04"}, body, dry=True)
        self.assertTrue(sid.startswith("acme-gap-"))
        self.assertFalse(os.path.exists(auto))
        evidence.store_evidence(body)
        sid = add_model.register_auto("acme", url, "Acme ZX-100", {"retrieved": "2026-12-04"}, body)
        text = open(auto, encoding="utf-8").read()
        self.assertIn(sid + ":", text)
        self.assertIn(_sha(body), text)

    def test_promote_uses_the_same_bytes_check(self):
        self._use_store()
        body = b"<p>Hello evidence</p>"
        sha = _sha(body)
        real = sources.load_sources

        def fake(root=None, include_auto=True):
            return {"demo": {"sha256": sha, "url": "https://example.test/x", "title": "Demo"}}

        sources.load_sources = fake
        try:
            with self.assertRaises(SystemExit) as missing:
                promote._lines_for(self.tmp, "demo")
            self.assertIn("refused", str(missing.exception))
            evidence.store_evidence(body)
            lines = promote._lines_for(self.tmp, "demo")
            self.assertTrue(any("Hello evidence" in line for line in lines))
        finally:
            sources.load_sources = real
        os.environ.pop("EVIDENCE_DIR", None)
        evidence._warned = False
        sources.load_sources = fake
        try:
            err = io.StringIO()
            with mock.patch("sys.stderr", err):
                with self.assertRaises(SystemExit) as unset:
                    promote._lines_for(self.tmp, "demo")
            self.assertIn("EVIDENCE_DIR is unset", err.getvalue())
            self.assertIn("bytes for source demo not found", str(unset.exception))
        finally:
            sources.load_sources = real


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
