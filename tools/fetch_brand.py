#!/usr/bin/env python3
"""Fetch every candidate product page for a sitemap-configured brand through the polite crawler.
Stops for the host at the first block (403/429/challenge). Cached pages are not re-requested.
  python3 tools/fetch_brand.py lg"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from crawl import Crawler, HostBlocked, Disallowed, candidates

if __name__ == "__main__":
    cr = Crawler(); brand = sys.argv[1]
    urls = candidates(cr, brand)
    print(f"{brand}: {len(urls)} candidate pages", flush=True)
    for u in urls:
        try:
            meta, body = cr.get(u); print(meta["status"], len(body), u, flush=True)
        except HostBlocked as e:
            print("BLOCKED", e, flush=True); break
        except Disallowed:
            print("DISALLOWED", u, flush=True)
