#!/usr/bin/env python3
"""The download tools keep the rules on the crawler page (bot.html). Talks only to a server on this computer.

  python3 tools/test_fetch_policy.py
"""
import contextlib
import http.server
import io
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crawl
import fetch

ROBOTS = b"User-agent: *\nDisallow: /private\n"


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append(self.path)
        self.server.agents.add(self.headers.get("User-Agent"))
        status, body, headers = self.server.pages.get(self.path, (404, b"not found", {}))
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class FetchPolicyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.optout = os.path.join(self.tmp, "optout.yaml")
        open(self.optout, "w").write("hosts: []\n")
        env = {k: v for k, v in os.environ.items() if k != "EVIDENCE_DIR" and not k.lower().endswith("_proxy")}
        for p in (mock.patch.object(crawl, "CACHE", os.path.join(self.tmp, "crawl")),
                  mock.patch.object(crawl, "OPTOUT_FILE", self.optout),
                  mock.patch.object(crawl.time, "sleep"),
                  mock.patch.dict(os.environ, env, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.a, self.b = self._site(), self._site()

    def _site(self):
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        s.pages, s.seen, s.agents = {"/robots.txt": (200, ROBOTS, {})}, [], set()
        s.host = f"127.0.0.1:{s.server_address[1]}"
        threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return s

    def get(self, site, path):
        return fetch.download(f"http://{site.host}{path}", os.path.join(self.tmp, "out", "doc"))

    def saved(self):
        return os.path.exists(os.path.join(self.tmp, "out", "doc"))

    def test_allowed_page_is_saved_under_the_bot_name(self):
        self.a.pages["/manual"] = (200, b"manual", {})
        self.assertEqual(self.get(self.a, "/manual"), b"manual")
        self.assertTrue(self.saved())
        self.assertEqual(self.a.seen, ["/robots.txt", "/manual"])
        self.assertEqual(self.a.agents, {crawl.UA})

    def test_robots_rule_is_obeyed(self):
        self.a.pages["/private/manual"] = (200, b"manual", {})
        with self.assertRaises(crawl.Disallowed):
            self.get(self.a, "/private/manual")
        self.assertEqual(self.a.seen, ["/robots.txt"])
        self.assertFalse(self.saved())

    def test_refusal_is_final(self):
        self.a.pages["/manual"] = (403, b"Access denied " * 100, {})
        for _ in range(2):
            with self.assertRaises(crawl.HostBlocked):
                self.get(self.a, "/manual")
        self.assertEqual(self.a.seen.count("/manual"), 1)
        self.assertFalse(self.saved())

    def test_missing_page_is_not_saved(self):
        with self.assertRaisesRegex(RuntimeError, "404"):
            self.get(self.a, "/gone")
        self.assertFalse(self.saved())

    def test_opted_out_host_gets_no_request(self):
        open(self.optout, "w").write(f"hosts: [{{host: '{self.a.host}', requested: 2026-12-31}}]\n")
        with self.assertRaises(crawl.HostBlocked):
            self.get(self.a, "/manual")
        self.assertEqual(self.a.seen, [])

    def test_robots_answering_429_means_stay_out(self):
        self.a.pages["/robots.txt"] = (429, b"slow down", {})
        self.a.pages["/manual"] = (200, b"manual", {})
        for _ in range(2):  # the second run must not read the saved 429 as "no rules"
            with self.assertRaises(crawl.Disallowed):
                self.get(self.a, "/manual")
        self.assertNotIn("/manual", self.a.seen)

    def test_redirect_target_is_checked_before_it_is_requested(self):
        self.a.pages["/ok"] = (302, b"", {"Location": f"http://{self.b.host}/manual"})
        self.a.pages["/bad"] = (302, b"", {"Location": f"http://{self.b.host}/private/manual"})
        self.b.pages["/manual"] = self.b.pages["/private/manual"] = (200, b"manual", {})
        self.assertEqual(self.get(self.a, "/ok"), b"manual")
        with self.assertRaises(crawl.Disallowed):
            self.get(self.a, "/bad")
        self.assertNotIn("/private/manual", self.b.seen)
        self.assertEqual(self.a.seen.count("/bad"), 1)

    def test_redirect_to_an_opted_out_host_is_refused(self):
        open(self.optout, "w").write(f"hosts: [{{host: '{self.b.host}', requested: 2026-12-31}}]\n")
        self.a.pages["/go"] = (302, b"", {"Location": f"http://{self.b.host}/manual"})
        with self.assertRaises(crawl.HostBlocked):
            self.get(self.a, "/go")
        self.assertEqual(self.b.seen, [])

    def test_two_hosts_whose_robots_files_redirect_to_each_other(self):
        for x, y in ((self.a, self.b), (self.b, self.a)):
            x.pages["/robots.txt"] = (302, b"", {"Location": f"http://{y.host}/robots.txt"})
        self.a.pages["/manual"] = (200, b"manual", {})
        with contextlib.suppress(crawl.Disallowed):  # must end, whatever the answer
            self.get(self.a, "/manual")

    def test_command_registers_nothing_after_a_refusal(self):
        self.a.pages["/manual"] = (403, b"Access denied", {})
        argv = ["fetch.py", "acme-test-policy", f"http://{self.a.host}/manual", "manual", "Acme manual"]
        paths = (os.path.join(self.tmp, "pdf"), os.path.join(self.tmp, "txt"))
        with (mock.patch.object(sys, "argv", argv), mock.patch.object(fetch, "load", return_value={}),
              mock.patch.object(fetch, "LOCK", os.path.join(self.tmp, "lock")), mock.patch.object(fetch, "save") as save,
              mock.patch.object(fetch, "cache_paths", return_value=paths), contextlib.redirect_stdout(io.StringIO()),
              self.assertRaisesRegex(SystemExit, "nothing registered")):
            fetch.main()
        save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
