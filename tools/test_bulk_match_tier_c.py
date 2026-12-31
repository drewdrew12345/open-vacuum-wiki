#!/usr/bin/env python3
"""Offline tests for tools/bulk_match_tier_c.py.

Sitemap XML, CDX id_ URLs, exact-case word-boundary model lines, the
40-word cap, DOM and heading filters, the two-line other-model guard, and
sitemap host and size guards are checked with fixtures. No network.

  python3 tools/test_bulk_match_tier_c.py
"""
import gzip
import json
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bulk_match_tier_c as bm
import copycheck
import crawl
import verify_quotes as vq


NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
SHOPVAC = (
    "https://web.archive.org/web/20010121161200id_/"
    "http://www.shopvac.com:80/2000/products/info/1x1/201-01.shtml"
)


def _words(n, last="NV352"):
    return " ".join(["alpha"] * (n - 1) + [last])


class SitemapTests(unittest.TestCase):
    def test_parse_urlset_index_namespace_and_gzip(self):
        urlset = (
            '<?xml version="1.0"?>'
            f'<urlset xmlns="{NS}">'
            "<url><loc> https://www.example.com/nv352.html </loc></url>"
            "<url><loc>https://www.example.com/other.html</loc></url>"
            "</urlset>"
        ).encode()
        kind, locs = bm.parse_sitemap(urlset)
        self.assertEqual(kind, "urlset")
        self.assertEqual(locs, [
            "https://www.example.com/nv352.html",
            "https://www.example.com/other.html",
        ])
        kind, locs = bm.parse_sitemap(gzip.compress(urlset))
        self.assertEqual(kind, "urlset")
        self.assertEqual(locs[0], "https://www.example.com/nv352.html")

        plain = b"<urlset><url><loc>https://www.example.com/plain.html</loc></url></urlset>"
        kind, locs = bm.parse_sitemap(b"\xef\xbb\xbf" + plain)
        self.assertEqual(kind, "urlset")
        self.assertEqual(locs, ["https://www.example.com/plain.html"])

        index = (
            '<?xml version="1.0"?>'
            f'<sitemapindex xmlns="{NS}">'
            "<sitemap><loc>https://www.example.com/products.xml</loc></sitemap>"
            "</sitemapindex>"
        ).encode()
        kind, locs = bm.parse_sitemap(index)
        self.assertEqual(kind, "index")
        self.assertEqual(locs, ["https://www.example.com/products.xml"])

    def test_robots_txt_sitemap_directives(self):
        text = "\n".join([
            "User-agent: *",
            "Disallow: /admin",
            "# Sitemap: https://ignored.example/nope",
            "Sitemap: https://www.example.com/sitemap.xml",
            "sitemap: https://www.example.com/products.xml",
        ])
        self.assertEqual(bm.sitemap_directives(text), [
            "https://www.example.com/sitemap.xml",
            "https://www.example.com/products.xml",
        ])
        seeds = bm.seed_sitemaps(
            ["www.example.com"],
            ["https://www.example.com/configured.xml"],
            {"www.example.com": text},
        )
        urls = [url for url, _required in seeds]
        self.assertEqual(urls, [
            "https://www.example.com/configured.xml",
            "https://www.example.com/products.xml",
            "https://www.example.com/sitemap.xml",
        ])
        required = {url: flag for url, flag in seeds}
        self.assertTrue(required["https://www.example.com/sitemap.xml"])
        self.assertTrue(required["https://www.example.com/configured.xml"])
        bare = bm.seed_sitemaps(["brand.example"], [], {})
        self.assertEqual(bare, [("https://brand.example/sitemap.xml", False)])

    def test_walk_follows_index_and_gzip(self):
        xml = (
            f'<urlset xmlns="{NS}">'
            "<url><loc>https://www.example.com/nv352.html</loc></url>"
            "<url><loc>https://www.example.com/nv3520.html</loc></url>"
            "</urlset>"
        ).encode()
        index = (
            f'<sitemapindex xmlns="{NS}">'
            "<sitemap><loc>https://www.example.com/products.xml.gz</loc></sitemap>"
            "</sitemapindex>"
        ).encode()
        pages = {
            "https://www.example.com/sitemap.xml": index,
            "https://www.example.com/products.xml.gz": gzip.compress(xml),
        }

        def get_bytes(url):
            if url in pages:
                return 200, pages[url], None
            return 404, b"", None

        got, errors = bm.walk_sitemaps([("https://www.example.com/sitemap.xml", True)], get_bytes)
        self.assertEqual(errors, [])
        self.assertEqual(got, [
            "https://www.example.com/nv352.html",
            "https://www.example.com/nv3520.html",
        ])

    def test_sitemap_fetch_stays_on_allowlist(self):
        index = (
            f'<sitemapindex xmlns="{NS}">'
            "<sitemap><loc>https://evil.example/s.xml</loc></sitemap>"
            "<sitemap><loc>http://169.254.169.254/latest/meta-data</loc></sitemap>"
            "<sitemap><loc>https://www.example.com/ok.xml</loc></sitemap>"
            "</sitemapindex>"
        ).encode()
        ok = (
            f'<urlset xmlns="{NS}">'
            "<url><loc>https://www.example.com/nv352.html</loc></url>"
            "<url><loc>https://evil.example/nv352.html</loc></url>"
            "<url><loc>http://169.254.169.254/nv352.html</loc></url>"
            "</urlset>"
        ).encode()
        called = []

        def get_bytes(url):
            called.append(url)
            if url == "https://www.example.com/sitemap.xml":
                return 200, index, None
            if url == "https://www.example.com/ok.xml":
                return 200, ok, None
            return 500, b"", "should not fetch"

        pages, errors = bm.walk_sitemaps(
            [("https://www.example.com/sitemap.xml", True)],
            get_bytes,
            hosts=["www.example.com"],
        )
        self.assertEqual(pages, ["https://www.example.com/nv352.html"])
        self.assertEqual(called, [
            "https://www.example.com/sitemap.xml",
            "https://www.example.com/ok.xml",
        ])
        joined = " ".join(err["url"] + " " + err["error"] for err in errors)
        self.assertIn("evil.example", joined)
        self.assertIn("169.254.169.254", joined)
        self.assertIn("allowlist", joined)
        self.assertIn("metadata", joined)

        called.clear()
        pages, errors = bm.walk_sitemaps(
            [("http://169.254.169.254/sitemap.xml", True)],
            get_bytes,
            hosts=None,
        )
        self.assertEqual(called, [])
        self.assertEqual(pages, [])
        self.assertTrue(any("169.254.169.254" in err["url"] for err in errors))

    def test_gzip_sitemap_is_capped(self):
        payload = b"x" * 80
        blob = gzip.compress(payload)
        with self.assertRaises(ValueError) as caught:
            bm.parse_sitemap(blob, max_bytes=32)
        self.assertIn("exceeds", str(caught.exception))
        small = gzip.compress(
            f'<urlset xmlns="{NS}"><url><loc>https://www.example.com/a</loc></url></urlset>'.encode()
        )
        kind, locs = bm.parse_sitemap(small, max_bytes=10000)
        self.assertEqual(kind, "urlset")
        self.assertEqual(locs, ["https://www.example.com/a"])

    def test_redirect_target_and_gzip_content_encoding(self):
        payload = b"x" * 80
        blob = gzip.compress(payload)
        with self.assertRaises(ValueError):
            bm.decompress_encoded(blob, {"Content-Encoding": "gzip"}, max_bytes=32)
        with self.assertRaises(ValueError):
            crawl.gunzip_limited(blob, max_bytes=32)
        plain = bm.decompress_encoded(gzip.compress(b"pagedata"), {"Content-Encoding": "gzip"}, max_bytes=1000)
        self.assertEqual(plain, b"pagedata")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/meta"):
                    self.send_response(302)
                    self.send_header("Location", "http://169.254.169.254/latest/meta-data")
                    self.end_headers()
                    return
                if self.path.startswith("/evil"):
                    self.send_response(302)
                    self.send_header("Location", "https://evil.example/sitemap.xml")
                    self.end_headers()
                    return
                if self.path.startswith("/gzip"):
                    raw = gzip.compress(b"pagedata")
                    self.send_response(200)
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self.send_response(404)
                self.end_headers()

            def log_message(self, fmt, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            status, body, _headers, err = bm.urlopen_checked(
                f"http://127.0.0.1:{port}/meta", timeout=5, hosts=["www.example.com"],
            )
            self.assertEqual(status, 0)
            self.assertEqual(body, b"")
            self.assertIn("private", err)
            status, body, _headers, err = bm.urlopen_checked(
                f"http://127.0.0.1:{port}/evil", timeout=5, hosts=["www.example.com"],
            )
            self.assertEqual(body, b"")
            self.assertIn("allowlist", err)
            status, body, _headers, err = bm.urlopen_checked(
                f"http://127.0.0.1:{port}/gzip", timeout=5, hosts=["www.example.com"],
            )
            self.assertEqual((status, body, err), (200, b"pagedata", None))
        finally:
            server.shutdown()
            server.server_close()

    def test_model_slug_token_match(self):
        self.assertTrue(bm.model_in_url("https://www.sharkninja.com/shark-navigator-nv352.html", "NV352"))
        self.assertTrue(bm.model_in_url("https://www.sharkninja.com/NV352.html", "nv352"))
        self.assertFalse(bm.model_in_url("https://www.sharkninja.com/nv3520.html", "NV352"))
        self.assertFalse(bm.model_in_url("https://www.sharkninja.com/xnv352.html", "NV352"))
        self.assertTrue(bm.model_in_url("https://www.example.com/u5043-930-upright", "U5043-930"))
        self.assertTrue(bm.model_in_url("https://www.example.com/u5043930.html", "U5043-930"))
        self.assertFalse(bm.model_in_url("https://www.example.com/u50439301.html", "U5043-930"))
        self.assertTrue(bm.model_in_url("https://www.example.com/air%20force%20AC9227", "AC9227"))
        self.assertFalse(bm.model_in_url("https://www.example.com/a", "A"))
        self.assertTrue(bm.host_allowed("https://shop.example.com/nv352", ["www.example.com"]))
        self.assertFalse(bm.host_allowed("https://evil.example/nv352", ["www.example.com"]))
        self.assertFalse(bm.host_allowed("https://web.archive.org/web/1/https://www.example.com/nv352", ["www.example.com"]))


class CdxTests(unittest.TestCase):
    def test_id_url_format(self):
        original = "http://www.shopvac.com:80/2000/products/info/1x1/201-01.shtml"
        self.assertEqual(bm.format_cdx_id_url("20010121161200", original, "200"), SHOPVAC)
        self.assertEqual(bm.format_cdx_id_url("20010121161200", original, 200), SHOPVAC)
        self.assertIsNone(bm.format_cdx_id_url("20010121161200", original, "404"))
        self.assertIsNone(bm.format_cdx_id_url("2019011504050", "https://www.example.com/nv352.html", "200"))
        self.assertIsNone(bm.format_cdx_id_url("201901150405067", "https://www.example.com/nv352.html", "200"))
        self.assertIsNone(bm.format_cdx_id_url("20190115040506", "ftp://www.example.com/nv352.html", "200"))
        self.assertIsNone(bm.format_cdx_id_url("20190115040506", "https://www.example.com/nv 352.html", "200"))

    def test_parse_keeps_http_200_and_query_shape(self):
        body = json.dumps([
            ["timestamp", "original", "statuscode"],
            ["20010121161200", "http://www.shopvac.com:80/2000/products/info/1x1/201-01.shtml", "200"],
            ["2019011504050", "https://www.example.com/nv352.html", "200"],
            ["20190116000000", "https://www.example.com/nv352.html", "404"],
            ["20190116000000", "https://www.example.com/nv352.html", 200],
        ]).encode()
        self.assertEqual(bm.cdx_id_urls(body), [
            SHOPVAC,
            "https://web.archive.org/web/20190116000000id_/https://www.example.com/nv352.html",
        ])
        self.assertEqual(bm.parse_cdx(b""), [])
        self.assertEqual(bm.parse_cdx(b"[]"), [])
        with self.assertRaises(ValueError):
            bm.parse_cdx(b'{"message": "no"}')

        url = bm.cdx_request_urls("example.com", ["NV352", "U5043-930"], 25)[0]
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        self.assertTrue(url.startswith("https://web.archive.org/cdx/search/cdx?"))
        self.assertEqual(query["url"], ["example.com"])
        self.assertEqual(query["matchType"], ["domain"])
        self.assertEqual(query["output"], ["json"])
        self.assertEqual(query["fl"], ["timestamp,original,statuscode"])
        self.assertEqual(query["collapse"], ["urlkey"])
        self.assertEqual(query["limit"], ["25"])
        self.assertIn("statuscode:200", query["filter"])
        original = [item for item in query["filter"] if item.startswith("original:")][0]
        self.assertIn("(?i)", original)
        self.assertIn("(?<!", original)
        self.assertIn("nv352", original)
        loose = bm.cdx_request_urls("example.com", ["NV352"], 25, bounded=False)[0]
        loose_q = urllib.parse.parse_qs(urllib.parse.urlsplit(loose).query)
        loose_original = [item for item in loose_q["filter"] if item.startswith("original:")][0]
        self.assertNotIn("(?<!", loose_original)
        self.assertEqual(bm.cdx_domains(["www.example.com", "example.com", "web.archive.org"]), ["example.com"])

    def test_http_400_retries_without_lookbehind(self):
        seen = []

        def get_bytes(url):
            seen.append(url)
            if "(?<!" in urllib.parse.unquote(url):
                return 400, b"bad regex", None
            body = json.dumps([
                ["timestamp", "original", "statuscode"],
                ["20190115040506", "https://www.example.com/nv352.html", "200"],
            ]).encode()
            return 200, body, None

        rows, errors = bm.cdx_fetch("example.com", ["NV352"], 10, get_bytes)
        self.assertEqual(errors, [])
        self.assertEqual(len(seen), 2)
        self.assertEqual(rows[0]["original"], "https://www.example.com/nv352.html")
        self.assertEqual(
            bm.format_cdx_id_url(rows[0]["timestamp"], rows[0]["original"], rows[0]["status"]),
            "https://web.archive.org/web/20190115040506id_/https://www.example.com/nv352.html",
        )


class QuoteTests(unittest.TestCase):
    def test_word_cap_matches_quote_checker(self):
        self.assertEqual(bm.MAX_WORDS, 40)
        self.assertEqual(bm.MAX_WORDS, copycheck.QUOTE_FAIL)

    def test_exact_case_word_boundary(self):
        self.assertTrue(bm.exact_model_in_line("Shark NV352 upright", "NV352"))
        self.assertTrue(bm.exact_model_in_line("NV352", "NV352"))
        self.assertTrue(bm.exact_model_in_line("(NV352)", "NV352"))
        self.assertTrue(bm.exact_model_in_line("NV352,", "NV352"))
        self.assertFalse(bm.exact_model_in_line("Shark nv352 upright", "NV352"))
        self.assertFalse(bm.exact_model_in_line("Shark NV3520 upright", "NV352"))
        self.assertFalse(bm.exact_model_in_line("Shark XNV352 upright", "NV352"))
        lines = [
            "Shark NV352 upright",
            "Shark nv352 upright",
            "Shark NV3520 upright",
            "See (NV352).",
            "sku: NV352 upright",
        ]
        hits = bm.select_quote_lines(lines, "NV352", "unknown", max_lines=10)
        self.assertEqual([hit["quote"] for hit in hits], ["Shark NV352 upright", "See (NV352)."])

    def test_at_most_40_words(self):
        keep = _words(40)
        drop = _words(41)
        hits = bm.select_quote_lines(
            ["Shark NV352 upright vacuum.", keep, drop],
            "NV352",
            "handheld",
            max_lines=10,
        )
        self.assertEqual([hit["quote"] for hit in hits], ["Shark NV352 upright vacuum.", keep])
        self.assertEqual(hits[1]["words"], 40)
        self.assertTrue(all(hit["words"] <= 40 for hit in hits))
        self.assertEqual(bm.line_word_count(drop), 41)
        self.assertEqual(bm.select_quote_lines([drop], "NV352", "unknown", max_lines=5), [])

    def test_specialty_machine_names_and_accessories(self):
        for line, kind, expected in (
            ("ZX9 replacement filter (for ash vacuum)", "ash_vacuum", False),
            ("ZX9 ash vacuum cleaner, replacement filter", "ash_vacuum", False),
            ("ZX9 replacement filter for an ash vacuum", "ash_vacuum", False),
            ("Replacement hose compatible with ZX9 ash vacuum", "ash_vacuum", False),
            ("ZX9 Touchless Vacuum Dustpan replacement HEPA filter", "vacuum_dustpan", False),
            ("SBAN0 touchless vacuum dustpan replacement filters", "vacuum_dustpan", False),
            ("ZX9 touchless vacuum dustpans – replacement bags", "vacuum_dustpan", False),
            ("ZX9 filter fits these touchless vacuum dustpans", "vacuum_dustpan", False),
            ("ZX9 touchless vacuum dustpan with HEPA filter", "vacuum_dustpan", True),
            ("Touchless vacuum dustpans like the ZX9", "vacuum_dustpan", True),
            ("ZX9 ash vacuum requires service", "ash_vacuum", True),
            ("ZX9 ASH VACUUM CLEANER", "ash_vacuum", True),
            ("ZX9 ash vacuum cleaner replacement filters", "ash_vacuum", False),
            ("ZX9 ash vacuum HEPA filter", "ash_vacuum", False),
            ("ZX9 ash vacuum replacement HEPA filter", "ash_vacuum", False),
            ("ZX9 ash vacuum replacement pre-filter", "ash_vacuum", False),
            ("ZX9 ash vacuum prefilter", "ash_vacuum", False),
            ("ZX9 ash vacuum replacement H13 high-efficiency filters", "ash_vacuum", False),
            ("ZX9 ash vacuum comes with a HEPA filter", "ash_vacuum", True),
            ("ZX9 ash vacuum with HEPA filter", "ash_vacuum", True),
            ("ZX9 dedicated mattress vacuum replacement brush", "mattress_vacuum", False),
            ("ZX9 Portable Spot Cleaning Machine", "carpet_cleaner", True),
            ("ZX9 portable spot cleaning machine replacement hose", "carpet_cleaner", False),
            ("ZX9 formula for a Pet Portable Spot Cleaning Machine", "carpet_cleaner", False),
            ("ZX9 kit fits the portable spot cleaning machine", "carpet_cleaner", False),
            ("Pet Portable Spot Cleaning Machine (“Machine”) is backed by a warranty.", "carpet_cleaner", True),
            ("ZX9 Portable Spot Cleaning Machine replacement water tank", "carpet_cleaner", False),
            ("ZX9 Portable Spot Cleaning Machine, replacement hose", "carpet_cleaner", False),
            ("ZX9 Portable Spot Cleaning Machine - new filter", "carpet_cleaner", False),
            ("ZX9 Portable Spot Cleaning Machine. New brush", "carpet_cleaner", False),
            ("ZX9 hose: Portable Spot Cleaning Machine", "carpet_cleaner", False),
            ("ZX9 Power Cord | Portable Spot Cleaning Machine", "carpet_cleaner", False),
            ("ZX9 Pump: Pet Portable Spot Cleaning Machine", "carpet_cleaner", False),
            ("ZX9 Pet Stain Remover – Use with Portable Spot Cleaning Machine", "carpet_cleaner", False),
            ("ZX9 Power cord - Portable Spot Cleaning Machine", "carpet_cleaner", False),
            ("ZX9 Portable Spot Cleaning Machine (“Machine”) is compatible with a kit", "carpet_cleaner", False),
            ("ZX9 portable spot cleaner", "carpet_cleaner", False),
            ("ZX9 portable spot cleaning machine pet stain solution", "carpet_cleaner", False),
            ("ZX9 ash vacuum hose", "ash_vacuum", False),
            ("ZX9 ash vacuumXL", "ash_vacuum", False),
            ("ZX9 wash vacuum", "ash_vacuum", False),
            ("ZX9 ash vacuum", "canister", False),
            ("ZX9 dedicated mattress vacuum attachment", "mattress_vacuum", False),
            ("ZX9 portable spot cleaning machine detergent", "carpet_cleaner", False),
            ("Fit the ash vacuum hose before starting the ZX9 ash vacuum.", "ash_vacuum", True),
        ):
            with self.subTest(line=line, kind=kind):
                self.assertEqual(vq.form_word_in(line, kind), expected)
                self.assertEqual(kind in dict(bm.form_words_in_line(line)), expected)

    def test_unknown_type_form_word_same_line_and_split(self):
        same = bm.select_quote_lines(["Shark NV352 upright vacuum."], "NV352", "unknown", max_lines=3)
        self.assertEqual(same[0]["form_word"], "upright")
        self.assertEqual(same[0]["suggested_type"], "upright")
        self.assertIsNone(same[0]["form_line"])

        long_form = " ".join(["upright"] + ["word"] * 40)
        hits = bm.select_quote_lines(
            ["Model NV352", long_form, "A small upright vacuum."],
            "NV352",
            "unknown",
            max_lines=3,
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["line"], 1)
        self.assertEqual(hits[0]["form_line"], 3)
        self.assertEqual(hits[0]["form_line_quote"], "A small upright vacuum.")
        self.assertEqual(hits[0]["suggested_type"], "upright")
        self.assertEqual(bm.line_word_count(long_form), 41)

    def test_html_visible_body_skips_script_head_and_long_lines(self):
        html = (
            "<!doctype html><html><head><title>NV352</title>"
            "<script>var x = 'NV352';</script></head><body>"
            "<h1>NV352 upright</h1>"
            "<p>Shark NV352 upright vacuum.</p>"
            "<p>" + _words(41) + "</p>"
            "</body></html>"
        ).encode()
        hits = bm.lines_for_document(html, "NV352", "unknown", max_lines=10)
        quotes = [hit["quote"] for hit in hits]
        self.assertIn("Shark NV352 upright vacuum.", quotes)
        self.assertNotIn("NV352", quotes)
        self.assertTrue(all(hit["words"] <= 40 for hit in hits))
        by_quote = {hit["quote"]: hit for hit in hits}
        self.assertTrue(by_quote["NV352 upright"]["heading"])
        self.assertIsNone(by_quote["NV352 upright"]["suggested_type"])
        body = by_quote["Shark NV352 upright vacuum."]
        self.assertFalse(body["heading"])
        self.assertEqual(body["suggested_type"], "upright")
        self.assertEqual(body["form_word"], "upright")

    def test_dom_regions_do_not_consume_ready_lines(self):
        html = (
            "<html><head><title>Shark NV352 Vacuum</title>"
            '<meta property="og:title" content="Buy the Shark NV352 now">'
            "</head><body>"
            '<nav class="breadcrumb"><a href="/">Home</a> NV352</nav>'
            '<div class="carousel related-products"><div class="product-card">NV352 upright</div></div>'
            '<div class="slider">NV352 slider</div>'
            '<div style="display:none">NV352 hidden deal</div>'
            '<span aria-hidden="true">NV352 secret</span>'
            '<div role="tabpanel" class="tab-pane">NV352 tab copy</div>'
            '<div class="faq accordion"><p>NV352 faq answer</p></div>'
            '<p class="footnote">NV352 footnote</p>'
            '<table class="compare"><tr><td>NV352</td><td>upright</td></tr></table>'
            "<table><tr><td>Model</td><td>NV352</td><td>NV353</td></tr>"
            "<tr><td>Type</td><td>NV352 upright</td></tr></table>"
            "<h2>NV352 details</h2>"
            "<h3>NV352 features</h3>"
            "<p>Buy the Shark NV352 now</p>"
            "<h1>NV352 upright</h1>"
            "<p>Shark NV352 upright vacuum.</p>"
            "</body></html>"
        ).encode()
        annotated, _metas = bm.annotated_html_lines(html)
        self.assertEqual(annotated, vq.extract_lines(html))
        hits = bm.lines_for_document(html, "NV352", "unknown", max_lines=3)
        quotes = [hit["quote"] for hit in hits]
        self.assertEqual(quotes, [
            "NV352 upright",
            "Shark NV352 upright vacuum.",
        ])
        self.assertTrue(hits[0]["heading"])
        self.assertIsNone(hits[0]["suggested_type"])
        self.assertFalse(hits[1]["heading"])
        self.assertEqual(hits[1]["suggested_type"], "upright")
        for blocked in (
            "Home NV352",
            "NV352 slider",
            "NV352 hidden deal",
            "NV352 secret",
            "NV352 tab copy",
            "NV352 faq answer",
            "NV352 footnote",
            "NV352 details",
            "NV352 features",
            "Buy the Shark NV352 now",
            "Type    NV352 upright",
            "NV353",
        ):
            self.assertFalse(any(blocked in quote for quote in quotes), blocked)

    def test_sku_breadcrumbs_do_not_hide_a_later_clean_occurrence(self):
        data = (
            '<html><body><div class="row" class="SKU-CRUMB-BOX current">'
            '<a>TK123 upright vacuum</a></div>'
            '<p>TK123 <a class="sku-crumb-item">upright vacuum</a></p>'
            '<p class="sku-crumb-item-note">TK123 upright vacuum</p></body></html>'
        ).encode()
        lines, metas = bm.annotated_html_lines(data)
        self.assertEqual(lines, vq.extract_lines(data))
        self.assertEqual(lines, ["TK123 upright vacuum"] * 3)
        self.assertEqual([m["excluded"] for m in metas], [True, True, False])
        hits = bm.lines_for_document(data, "TK123", "unknown")
        self.assertEqual([hit["line"] for hit in hits], [3])

    def test_h1_may_match_title_og_title_line_may_not(self):
        html = (
            "<html><head><title>NV352</title>"
            '<meta property="og:title" content="Shark NV352 sale">'
            "</head><body>"
            "<h1>NV352</h1>"
            "<h2>NV352 overview</h2>"
            "<p>Shark NV352 sale</p>"
            "<p>Shark NV352 upright vacuum.</p>"
            "</body></html>"
        ).encode()
        hits = bm.lines_for_document(html, "NV352", "upright", max_lines=3)
        quotes = [hit["quote"] for hit in hits]
        self.assertEqual(quotes, ["NV352", "Shark NV352 upright vacuum."])
        self.assertTrue(hits[0]["heading"])
        self.assertFalse(hits[1]["heading"])

    def test_form_line_rejects_other_model(self):
        hits = bm.select_quote_lines(
            ["Model NV352", "NV353 Upright", "This upright vacuum."],
            "NV352",
            "unknown",
            max_lines=3,
        )
        self.assertEqual(hits[0]["form_line"], 3)
        self.assertEqual(hits[0]["form_line_quote"], "This upright vacuum.")
        self.assertEqual(hits[0]["suggested_type"], "upright")
        hyphen = bm.select_quote_lines(
            ["Model NV352", "NV-353 Upright", "This upright vacuum."],
            "NV352",
            "unknown",
            max_lines=3,
        )
        self.assertEqual(hyphen[0]["form_line"], 3)
        volts = bm.select_quote_lines(
            ["Model NV352", "120V upright"],
            "NV352",
            "unknown",
            max_lines=3,
        )
        self.assertEqual(volts[0]["form_line"], 2)
        self.assertEqual(volts[0]["form_line_quote"], "120V upright")
        only = bm.select_quote_lines(
            ["Model NV352", "NV353 Upright"],
            "NV352",
            "unknown",
            max_lines=3,
        )
        self.assertIsNone(only[0]["form_line"])
        self.assertIsNone(only[0]["suggested_type"])
        html = (
            b"<html><body><p>Model NV352</p>"
            b'<p class="footnote">An upright vacuum.</p>'
            b"<p>This upright vacuum.</p></body></html>"
        )
        doc_hits = bm.lines_for_document(html, "NV352", "unknown", max_lines=3)
        self.assertEqual(doc_hits[0]["form_line"], 3)
        self.assertEqual(doc_hits[0]["form_line_quote"], "This upright vacuum.")

    def test_customer_text_is_not_a_manufacturer_line(self):
        for marker in ('class="DM_reviews_summary"', 'class="DM_goodReviews"',
                       'class="DM_good-reviews"', 'class="DM_good-reviews-new"',
                       'class="DM_gr-reviewList"', 'id="js-panelReviewsList"',
                       'class="reviewsItem vcr-show"', 'class="x" class="JS-ReviewsContent"',
                       'class="review_ai"', 'class="review_ai_content"',
                       'class="jdgm-rev jdgm-divider-top"', 'class="jdgm-rev__body"',
                       'id="judgeme_product_reviews"', 'class="jdgm-ssr-reviews__list"',
                       'id="looxReviews"', 'class="loox-reviews-default"',
                       'class="loox-review-body"', 'id="bazaarvoice-review-display"',
                       'data-bv-show="reviews"',
                       'class="jdgm-rev" class="extra"',
                       'itemtype="https://schema.org/Review"', 'itemprop="review"',
                       'itemprop="reviewBody description"'):
            with self.subTest(marker=marker):
                body = (f'<div {marker}><p>ZX9 upright</p></div>'
                        '<p class="preview DM_gt-reviews reviewsItem-count" itemprop="reviewCount">ZX9 upright</p>').encode()
                hits = bm.lines_for_document(body, "ZX9", "unknown", max_lines=1)
                self.assertEqual([h["line"] for h in hits], [2])
        body = b'<div class="jdgm-rev"><p>An upright vacuum</p></div><p>ZX9</p>'
        hits = bm.lines_for_document(body, "ZX9", "unknown")
        self.assertIsNone(hits[0]["form_line"])

    def test_blog_product_cards_excluded_before_ranking(self):
        data = (b'<div class="blog_blog__abc"><div><h3>Related <span> Products</span></h3>'
                b'<div>ZX9 upright</div><a href="/shop/model"><div>ZX9 upright</div></a></div>'
                b'<div><h3>Product care</h3><p>ZX9 upright</p></div></div>')
        hits = bm.lines_for_document(data, "ZX9", "unknown", max_lines=1)
        self.assertEqual([hit["line"] for hit in hits], [5])

    def test_purchase_bar_is_skipped_before_ranking_and_split_search(self):
        data = (b'<div class="products-drop products-top"><div class="name"><span>ZX9 upright</span>'
                b'</div><div>upright vacuum</div></div><p>ZX9</p>')
        hits = bm.lines_for_document(data, "ZX9", "unknown", max_lines=1)
        self.assertEqual([(h["line"], h["form_line"]) for h in hits], [(3, None)])

    def test_model_controls_cannot_supply_a_code_or_a_form(self):
        data = (b'<a class="model-link form-control"><div>ZX9 upright</div></a>'
                b'<section class="store-recommendations"><p>upright vacuum</p></section>'
                b'<p><a class="model-link">ZX9</a></p>')
        hits = bm.lines_for_document(data, "ZX9", "unknown")
        self.assertEqual([hit["line"] for hit in hits], [3])
        self.assertIsNone(hits[0]["form_line"])
        clean = (b'<a class="model-link form-control-label"><div>ZX9 upright</div></a>'
                 b'<a class="model-link-note form-control"><div>ZX9 upright vacuum</div></a>')
        hits = bm.lines_for_document(clean, "ZX9", "unknown")
        self.assertEqual([hit["line"] for hit in hits], [1, 2])

    def test_variant_controls_cannot_supply_a_code_or_a_form(self):
        data = (b'<div><label v-track-click:select_product_model="{}"><b>ZX9</b></label></div>'
                b'<div><select class="as-product-variant"><option>upright vacuum</option></select></div>'
                b'<p><label for="spec">ZX9</label></p>')
        hits = bm.lines_for_document(data, "ZX9", "unknown")
        self.assertEqual([(h["line"], h["form_line"]) for h in hits], [(3, None)])

    def test_search_queries_do_not_pair_with_product_text(self):
        data = (b'<h1>Results for &quot;ZX9&quot;</h1>'
                b'<div>13 item(s) found for "<span>ZX9</span>"</div>'
                b'<p>upright vacuum</p>')
        self.assertEqual(bm.lines_for_document(data, "ZX9", "unknown"), [])
        clean = data + b'<p>ZX9 upright vacuum</p>'
        hits = bm.lines_for_document(clean, "ZX9", "unknown", max_lines=1)
        self.assertEqual([h["line"] for h in hits], [4])

    def test_void_elements_do_not_exclude_clean_siblings(self):
        data = (b'<input hidden><p>ZX9 upright</p><img aria-hidden="true">'
                b'<div data-bv-show="reviews"><p>ZX9 upright</p></div>'
                b'<p data-bv-show="rating_summary">ZX9 upright</p>'
                b'<section class="caty-tabs__pane"><p>ZX9 upright</p></section>'
                b'<div class="relate-products"><p>ZX9 upright</p></div>')
        hits = bm.lines_for_document(data, "ZX9", "unknown")
        self.assertEqual([h["line"] for h in hits], [1, 3])

    def test_expanded_dom_sections_are_not_ready(self):
        html = (
            "<html><body>"
            "<nav><p>NV352 in nav</p></nav>"
            "<footer><p>NV352 in footer</p></footer>"
            '<ol aria-label="Breadcrumb"><li>NV352 crumb</li></ol>'
            '<div itemtype="https://schema.org/BreadcrumbList">NV352 list</div>'
            '<div class="you-may-also-like"><p>NV352 also like</p></div>'
            '<div class="d-none"><p>NV352 d-none</p></div>'
            '<div class="sr-only"><p>NV352 sr-only</p></div>'
            '<div class="hide-mobile"><p>NV352 hide-mobile</p></div>'
            "<details><p>NV352 closed</p></details>"
            "<div inert><p>NV352 inert</p></div>"
            "<template><p>NV352 template</p></template>"
            "<dialog><p>NV352 dialog</p></dialog>"
            '<div class="tab-content"><p>NV352 tab content</p></div>'
            '<div id="tab-1"><p>NV352 tab id</p></div>'
            '<div role="tab">NV352 tab role</div>'
            "<p><sup>NV352 footnote</sup></p>"
            '<table id="table-specs"><tr><td>NV352</td><td>upright</td></tr></table>'
            "<details open><p>Shark NV352 upright vacuum.</p></details>"
            "</body></html>"
        ).encode()
        annotated, _metas = bm.annotated_html_lines(html)
        self.assertEqual(annotated, vq.extract_lines(html))
        hits = bm.lines_for_document(html, "NV352", "unknown", max_lines=3)
        quotes = [hit["quote"] for hit in hits]
        self.assertEqual(quotes, ["NV352    upright", "Shark NV352 upright vacuum."])
        for blocked in (
            "NV352 in nav",
            "NV352 in footer",
            "NV352 crumb",
            "NV352 list",
            "NV352 also like",
            "NV352 d-none",
            "NV352 sr-only",
            "NV352 hide-mobile",
            "NV352 closed",
            "NV352 inert",
            "NV352 template",
            "NV352 dialog",
            "NV352 tab content",
            "NV352 tab id",
            "NV352 tab role",
            "NV352 footnote",
        ):
            self.assertNotIn(blocked, quotes)

    def test_other_model_anywhere_excludes_every_row(self):
        html = (
            "<html><body>"
            "<table><tr><td>Model</td><td>NV352</td></tr>"
            "<tr><td>Also</td><td>NV352 canister</td></tr></table>"
            "<table><tr><td>Model</td><td>NV352</td><td>NV353</td></tr>"
            "<tr><td>Keep</td><td>NV352 upright</td></tr></table>"
            "<p>Shark NV352 upright vacuum.</p>"
            "</body></html>"
        ).encode()
        hits = bm.lines_for_document(html, "NV352", "unknown", max_lines=5)
        quotes = [hit["quote"] for hit in hits]
        self.assertIn("Model    NV352", quotes)
        self.assertIn("Also    NV352 canister", quotes)
        self.assertIn("Shark NV352 upright vacuum.", quotes)
        self.assertFalse(any("NV353" in quote for quote in quotes))
        self.assertNotIn("Keep    NV352 upright", quotes)

    def test_form_line_skips_disallowed_sections(self):
        html = (
            "<html><body><p>Model NV352</p>"
            "<table><tr><td>NV353 upright</td></tr>"
            "<tr><td>A handheld vacuum.</td></tr></table>"
            "<nav><p>A canister vacuum.</p></nav>"
            "<footer><p>A stick vacuum.</p></footer>"
            "<details><p>A robot vacuum.</p></details>"
            "<p><sup>1</sup> An upright note.</p>"
            "<p>This wet and dry floor washer.</p>"
            "</body></html>"
        ).encode()
        hits = bm.lines_for_document(html, "NV352", "unknown", max_lines=3)
        self.assertEqual(hits[0]["quote"], "Model NV352")
        self.assertEqual(hits[0]["form_line_quote"], "This wet and dry floor washer.")
        self.assertEqual(hits[0]["form_type"], "wet_clean")
        self.assertGreater(hits[0]["form_line"], 1)

    def test_wet_clean_phrase_beats_shared_wet_and_dry(self):
        specific = bm.form_words_in_line("wet and dry floor washer")
        self.assertEqual(specific[0][0], "wet_clean")
        shared = bm.form_words_in_line("wet and dry vacuum")
        self.assertEqual(shared[0][0], "wet_dry")
        self.assertEqual(bm.form_words_in_line("wet and dry hard floor")[0][0], "wet_clean")


class ScanTests(unittest.TestCase):
    def test_load_tier_c_orders_limit_and_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            brand = "acme"
            folder = os.path.join(tmp, "data", "models", brand)
            os.makedirs(folder)
            for name, tier, number in (
                ("acme-a.yaml", "C", "A1"),
                ("acme-b.yaml", "A", "B2"),
                ("acme-c.yaml", "C", "C9"),
            ):
                doc = {
                    "kind": "model",
                    "tier": tier,
                    "id": name[:-5],
                    "brand": brand,
                    "name": f"Acme {number}",
                    "model_number": {"v": number},
                    "type": "unknown",
                }
                with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                    yaml.safe_dump(doc, handle)
            first, errs = bm.load_tier_c(tmp, brand, limit=1, offset=0, model_filter=None)
            self.assertEqual(errs, [])
            self.assertEqual([m["model_number"] for m in first], ["A1"])
            second, _ = bm.load_tier_c(tmp, brand, limit=1, offset=1, model_filter=None)
            self.assertEqual([m["model_number"] for m in second], ["C9"])
            both, _ = bm.load_tier_c(tmp, brand, limit=10, offset=0, model_filter=None)
            self.assertEqual([m["id"] for m in both], ["acme-a", "acme-c"])
            only, _ = bm.load_tier_c(tmp, brand, limit=10, offset=0, model_filter="C9")
            self.assertEqual([m["id"] for m in only], ["acme-c"])
            with self.assertRaises(SystemExit):
                bm.load_tier_c(tmp, "../acme", 1, 0, None)
            with self.assertRaises(SystemExit):
                bm.load_tier_c(tmp, "missing", 1, 0, None)

    def test_scan_sitemap_and_cdx_offline(self):
        index = (
            f'<sitemapindex xmlns="{NS}">'
            "<sitemap><loc>https://www.example.com/products.xml</loc></sitemap>"
            "</sitemapindex>"
        ).encode()
        pages = (
            f'<urlset xmlns="{NS}">'
            "<url><loc>https://www.example.com/vacuums/nv352.html</loc></url>"
            "<url><loc>https://www.example.com/vacuums/nv3520.html</loc></url>"
            "<url><loc>https://evil.example/nv352.html</loc></url>"
            "</urlset>"
        ).encode()
        robots = b"User-agent: *\nSitemap: https://www.example.com/sitemap.xml\n"
        cdx = json.dumps([
            ["timestamp", "original", "statuscode"],
            ["20190115040506", "https://www.example.com/vacuums/nv352.html", "200"],
            ["20190115040506", "https://www.example.com/vacuums/nv3520.html", "200"],
            ["2019011504050", "https://www.example.com/vacuums/nv352.html", "200"],
            ["20190116000000", "https://www.example.com/other/nv352.html", "404"],
        ]).encode()
        archive = "https://web.archive.org/web/20190115040506id_/https://www.example.com/vacuums/nv352.html"
        html = (
            b"<html><head><title>NV352</title><script>NV352</script></head><body>"
            b"<p>Shark NV352 upright vacuum.</p>"
            b"<p>" + _words(41).encode() + b"</p></body></html>"
        )
        calls = []

        def get_bytes(url):
            calls.append(url)
            if url == "https://www.example.com/robots.txt":
                return 200, robots, None
            if url == "https://www.example.com/sitemap.xml":
                return 200, index, None
            if url == "https://www.example.com/products.xml":
                return 200, pages, None
            if url.startswith("https://web.archive.org/cdx/search/cdx?"):
                return 200, cdx, None
            if url == archive:
                return 200, html, None
            return 404, b"", None

        model = {
            "id": "acme-nv352",
            "brand": "acme",
            "model_number": "NV352",
            "type": "unknown",
            "name": "Acme NV352",
            "path": "data/models/acme/acme-nv352.yaml",
        }
        report = bm.run(
            [("acme", [model], ["www.example.com"], [], [])],
            get_bytes,
            fetch=True,
            limit=1,
            offset=0,
            max_per_model=5,
            max_lines=3,
            cdx_limit=25,
            log=lambda _msg: None,
        )
        self.assertEqual(report["models_scanned"], 1)
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(report["candidates"]), 1)
        row = report["candidates"][0]
        self.assertEqual(row["via"], "sitemap+cdx")
        self.assertEqual(row["url"], "https://www.example.com/vacuums/nv352.html")
        self.assertEqual(row["archive_url"], archive)
        self.assertEqual(row["quote"], "Shark NV352 upright vacuum.")
        self.assertLessEqual(row["words"], 40)
        self.assertTrue(row["ready"])
        self.assertEqual(row["line"], 1)
        self.assertEqual(row["suggested_type"], "upright")
        self.assertNotIn("https://www.example.com/vacuums/nv352.html", calls)
        self.assertIn(archive, calls)
        self.assertEqual(shlex.split(row["promote_model_number"]), [
            "python3", "tools/promote.py", "--page", "acme-nv352", "--field", "model_number",
            "--source", "acme-bulk-vacuums-nv352-html", "--line", "1",
        ])
        self.assertEqual(shlex.split(row["promote_type_basis"]), [
            "python3", "tools/promote.py", "--page", "acme-nv352", "--field", "type_basis",
            "--source", "acme-bulk-vacuums-nv352-html", "--line", "1",
        ])
        self.assertIn("suggested_type", row["type_basis_note"])
        split = bm.promote_command("acme-nv352", "type_basis", "acme-bulk-x", 1, 3)
        self.assertEqual(shlex.split(split)[-4:], ["--line", "1", "--form-line", "3"])
        fetched = shlex.split(row["fetch_register"])
        self.assertEqual(fetched[:3], ["python3", "tools/fetch.py", "acme-bulk-vacuums-nv352-html"])
        self.assertEqual(fetched[3], archive)
        self.assertEqual(fetched[4], "oem_web")
        text = bm.render(report, "json")
        self.assertEqual(text, bm.render(report, "json"))
        table = bm.render(report, "tsv")
        self.assertTrue(table.startswith("brand\tpage\tmodel_number\t"))
        self.assertIn("Shark NV352 upright vacuum.", table)

    def test_digit_free_model_is_skipped(self):
        model = {
            "id": "acme-pure",
            "brand": "acme",
            "model_number": "Pure",
            "type": "unknown",
            "name": "Acme Pure",
        }
        report = bm.run(
            [("acme", [model], ["www.example.com"], [], [])],
            lambda url: (404, b"", None),
            fetch=False,
            limit=1,
            offset=0,
            max_per_model=5,
            max_lines=3,
            cdx_limit=10,
            log=lambda _msg: None,
        )
        self.assertEqual(report["candidates"], [])
        self.assertTrue(any("not searched" in err["error"] for err in report["errors"]))


class ClientTests(unittest.TestCase):
    def test_same_host_waits_and_retries(self):
        clock = {"t": 100.0}
        sleeps = []

        def now():
            return clock["t"]

        def sleep(seconds):
            sleeps.append(seconds)
            clock["t"] += seconds

        def opener(url, timeout):
            self.assertEqual(timeout, 45)
            return 200, b"ok", {}

        client = bm.PoliteClient(delay=2.0, timeout=45, retries=3, sleep=sleep, now=now, opener=opener)
        client.get("https://web.archive.org/cdx/search/cdx?a=1")
        client.get("https://web.archive.org/cdx/search/cdx?a=2")
        client.get("https://example.com/sitemap.xml")
        self.assertEqual(sleeps, [2.0])

        calls = {"n": 0}

        def flaky(url, timeout):
            calls["n"] += 1
            if calls["n"] == 1:
                return 503, b"", {}
            return 200, b"ok", {}

        clock2 = {"t": 0.0}
        sleeps2 = []

        def now2():
            return clock2["t"]

        def sleep2(seconds):
            sleeps2.append(seconds)
            clock2["t"] += seconds

        client = bm.PoliteClient(delay=2.0, timeout=45, retries=3, sleep=sleep2, now=now2, opener=flaky)
        status, body, err = client.get("https://web.archive.org/cdx/search/cdx?a=1")
        self.assertEqual((status, body, err), (200, b"ok", None))
        self.assertEqual(calls["n"], 2)
        self.assertGreaterEqual(sleeps2[0], 2.0)

        once = {"n": 0}

        def missing(url, timeout):
            once["n"] += 1
            return 404, b"", {}

        client = bm.PoliteClient(delay=2.0, retries=3, sleep=lambda _s: None, now=lambda: 0.0, opener=missing)
        status, _body, err = client.get("https://web.archive.org/cdx/search/cdx?missing=1")
        self.assertEqual(status, 404)
        self.assertIsNone(err)
        self.assertEqual(once["n"], 1)

    def test_help_and_output_path(self):
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bulk_match_tier_c.py")
        result = subprocess.run([sys.executable, script, "--help"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for flag in ("--brand", "--brands", "--limit", "--fetch", "--format"):
            self.assertIn(flag, result.stdout)
        with self.assertRaises(SystemExit) as caught:
            bm.assert_output_allowed(os.path.join(bm.ROOT, "data", "out.json"), bm.ROOT)
        self.assertIn("data/", str(caught.exception))
        with tempfile.TemporaryDirectory() as tmp:
            bm.assert_output_allowed(os.path.join(tmp, "out.json"), bm.ROOT)
            link = os.path.join(tmp, "sneaky")
            os.symlink(os.path.join(bm.ROOT, "data"), link)
            via_link = os.path.join(link, "out.json")
            abspath_dest = os.path.abspath(via_link)
            data = os.path.join(os.path.abspath(bm.ROOT), "data")
            self.assertFalse(abspath_dest == data or abspath_dest.startswith(data + os.sep))
            with self.assertRaises(SystemExit) as caught:
                bm.assert_output_allowed(via_link, bm.ROOT)
            self.assertIn("data/", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
