#!/usr/bin/env python3
"""Report replacement candidates from saved evidence without writing pages or fetching anything.

EVIDENCE_DIR=... python3 tools/orderable_candidates.py [--brand BRAND] [--check] [MODEL_ID ...]

Default scope is every Tier A/B page without a numbered or named replacement. Explicit IDs
also work for pages with parts. One JSON object per page on stdout, totals on stderr. Offers
from different sources stay separate for review. Boxed attachments do not count as replacements.
With --check, test each candidate separately against the original page with strict DOM checking.
A passing quote still needs a human to check the fit and any conflicting existing entries.
"""
import argparse
from collections import Counter
from copy import deepcopy
from functools import lru_cache
import json
import os
from pathlib import Path
import sys

import yaml

import accessory_cards
import supply_rows
import box_list
import device_lists
import dom_lint
import fit_cards
import name_lists
import part_pages
import series_lists
import sources
import spec_rows
import store_records
import verify_quotes as quotes


def orderable(doc):
    return any(entry.get("part_number") or entry.get("replacement_name")
               for group in ("parts", "consumables") for entry in doc.get(group) or [])


def eligible(doc, explicit=False):
    return (doc.get("kind") == "model" and doc.get("tier", "A") in ("A", "B")
            and (explicit or not orderable(doc)))


def check_offer(doc, group, entry, registry, catalog):
    trial = deepcopy(doc)
    trial[group] = (trial.get(group) or []) + [entry]
    for claim in entry.values():
        if isinstance(claim, dict) and claim.get("src") and claim["src"] not in trial["sources"]:
            trial["sources"].append(claim["src"])
    failures = []
    quotes.check_page(trial, registry, {}, failures, base_doc=doc, catalog=catalog, strict_dom=True)
    return [[field, why] for _, field, why in failures]


class Brand:
    """Keep the cross-model catalogues for one brand in memory at a time."""

    def __init__(self, brand, registry, catalog, read_bytes):
        self.catalog, self.registry, self.read_bytes = catalog, registry, read_bytes
        self.index = {k: e for k, e in registry.items() if k.startswith(brand + "-")}
        self.stores, self.parts, self.cards = {}, {}, []
        for key, entry in self.index.items():
            typ, url = entry.get("source_type"), str(entry.get("url"))
            if typ in store_records.SOURCES and "products.json" in url:
                if data := self.read(key):
                    self.stores[key] = data
            if typ == "oem_web" and key.startswith(brand + "-part-"):
                if data := self.read(key):
                    self.parts[key] = data, quotes.extract_lines(data), dom_lint.index_document(data)[0]
            if brand == fit_cards.BRAND and typ in fit_cards.SOURCES and "ecovacs.com/" in url:
                data = self.read(key)
                if data and data[:4] != b"%PDF" and b"ompatible with" in data:
                    self.cards.append((key, quotes.extract_lines(data), fit_cards.store(url)))
        matcher = {"irobot": name_lists, "bissell": series_lists, "karcher": device_lists}.get(brand)
        self.matcher = matcher
        self.lists = matcher.load_pages(self.index, self.read) if matcher else {}

    def read(self, key):
        digest = (self.registry.get(key) or {}).get("sha256")
        return self.read_bytes(digest) if digest else None

    def offers(self, doc):
        others = quotes.other_brand_codes(doc, self.catalog)
        yield store_records, store_records.find(doc, self.stores, self.registry)
        yield part_pages, part_pages.find(doc, self.parts, others)
        if self.matcher:
            yield self.matcher, self.matcher.find(doc, self.lists, others)
        if self.cards:
            yield fit_cards, fit_cards.find(doc, self.cards)
        own = {}
        for key in doc.get("sources") or []:
            src = self.registry.get(key) or {}
            if src.get("source_type") in accessory_cards.SOURCES and (data := self.read(key)):
                own[key] = data, str(src.get("retrieved"))[:10] if doc.get("tier") == "B" else None
        yield accessory_cards, accessory_cards.find(doc, own)
        if doc.get("brand") == supply_rows.BRAND:
            yield supply_rows, supply_rows.find(doc, self.registry, self.read)
        yield spec_rows, spec_rows.find_parts(doc, self.registry, self.catalog, self.read)
        if (doc.get("model_number") or {}).get("v"):
            _, boxes = box_list.additions(doc, self.index, self.catalog, self.read_bytes)
            yield box_list, [(g, entry) for g, entries in boxes.items() for entry in entries]

    def report(self, doc, check):
        result = {"model": doc["id"], "offers": [], "attachments": []}
        for reader, entries in self.offers(doc):
            for group, entry in entries:
                row = {"finder": reader.__name__, "group": group, "entry": entry}
                if check:
                    row["failures"] = check_offer(doc, group, entry, self.registry, self.catalog)
                result["attachments" if group == "attachments" else "offers"].append(row)
        return result


@lru_cache(maxsize=12)
def read_bytes(digest):
    return quotes.evidence_bytes(digest, {})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--brand", action="append", help="limit to one maker, repeatable")
    parser.add_argument("--check", action="store_true", help="recheck each proposed edit in memory")
    parser.add_argument("ids", nargs="*", metavar="MODEL_ID")
    args = parser.parse_args(argv)
    if not os.environ.get("EVIDENCE_DIR") or not (Path(os.environ["EVIDENCE_DIR"]) / "by-sha256").is_dir():
        parser.error("EVIDENCE_DIR must contain the by-sha256 evidence store")
    wanted, totals = set(args.ids), Counter()
    root = Path(sources.ROOT) / "data" / "models"
    registry = sources.load_sources(include_auto=True)
    folders = {p.name: p for p in root.iterdir() if p.is_dir()}
    for brand in sorted(set(args.brand or folders)):
        if brand not in folders:
            parser.error(f"no folder for {brand}")
        scan = None
        for path in sorted(folders[brand].glob("*.yaml")):
            if args.ids and path.stem not in wanted:
                continue
            doc = yaml.load(path.read_bytes(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
            if not eligible(doc, bool(args.ids)):
                continue
            if doc["brand"] != brand or doc["id"] != path.stem:
                parser.error(f"unexpected brand or model in {path.name}")
            wanted.discard(doc["id"])
            if scan is None:
                scan = Brand(brand, registry, quotes.load_brand_catalog(sources.ROOT, brand), read_bytes)
            result = scan.report(doc, args.check)
            totals["scanned"] += 1
            totals["with_offers"] += bool(result["offers"])
            totals["offers"] += len(result["offers"])
            totals["attachments"] += len(result["attachments"])
            print(json.dumps(result, ensure_ascii=False, sort_keys=True), flush=True)
    if wanted:
        parser.error("no matching full page for " + ", ".join(sorted(wanted)))
    print(json.dumps(dict(totals), sort_keys=True), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
