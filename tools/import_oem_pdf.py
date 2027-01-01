#!/usr/bin/env python3
"""Import one independently identified manufacturer PDF into the CI evidence store.

No redirects, cookies, arbitrary URL paths, registry changes or file replacement.
The manual workflow supplies a reviewed URL and the digest of the local capture.
"""
import hashlib
import http.client
import os
from pathlib import Path
import re
import ssl
from urllib.parse import urlsplit

import crawl

PATHS = {
    "support.roborock.com": r"/hc/en-us/article_attachments/[0-9]{10,18}",
    "gl-files.roborock.com": r"/product/center/images/v[0-9a-f]{10,32}\.pdf",
    "media.miele.com": r"/downloads/n-/us/FS_[0-9]{6,10}_USE_US-en-US\.pdf",
}
# Roborock also serves named PDFs. Allow only the reviewed file and its exact
# digest, without accepting other paths in the manuals directory.
PINNED = {
    "https://gl-files.roborock.com/product/center/manuals/Roborock%20Qrevo%202%20Pro%20FCC%20User%20Manual.vum9ib3jvy2.pdf":
        "f96c9f049a267eca96f8892e6f0a0ce76ce5c0298a9ecc12f11d32b4adf50e78",
}
LIMIT = 20 * 1024 * 1024


def source(url):
    parts = urlsplit(url)
    host, path = parts.netloc, parts.path
    if (host not in PATHS or (url not in PINNED and not re.fullmatch(PATHS[host], path))
            or url != f"https://{host}{path}"):
        raise ValueError("Expected an approved manufacturer PDF URL")
    return host, path


def fetch(host, path):
    crawler = crawl.Crawler()
    crawler.check(f"https://{host}{path}")  # opt-out list, blocked hosts and robots.txt
    crawler._wait(host)
    # One HTTPS request. A redirect cannot move this request to another host.
    conn = http.client.HTTPSConnection(host, timeout=30, context=ssl.create_default_context())
    try:
        conn.request("GET", path, headers={"User-Agent": crawl.UA, "Accept": "application/pdf"})
        reply = conn.getresponse()
        if reply.status != 200:
            raise ValueError(f"Manufacturer HTTP status {reply.status}")
        return reply.read(LIMIT + 1)
    finally:
        conn.close()


def ingest(url, digest, root):
    host, path = source(url)
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Expected a lowercase SHA-256 digest")
    if url in PINNED and digest != PINNED[url]:
        raise ValueError("The supplied digest differs from the reviewed manual")
    folder = root / "by-sha256"
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("The existing evidence store must be mounted")
    data = fetch(host, path)
    if len(data) > LIMIT or not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise ValueError("Expected a complete PDF up to 20 MiB")
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Downloaded bytes differ from the reviewed capture")

    # The CI mount does not support hard links. Exclusive creation also protects
    # against a concurrent writer publishing the same capture between checks.
    dest = folder / digest
    try:
        stream = dest.open("xb")
    except FileExistsError:
        created = False
    else:
        created = True
        try:
            with stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            dest.unlink(missing_ok=True)
            raise
    if dest.is_symlink() or not dest.is_file() or dest.stat().st_size != len(data) or dest.read_bytes() != data:
        raise ValueError("Stored bytes do not match the capture")
    return created


if __name__ == "__main__":
    digest = os.environ["PDF_SHA256"]
    created = ingest(os.environ["PDF_URL"], digest, Path(os.environ["EVIDENCE_DIR"]))
    print("Imported" if created else "Already present", digest)
