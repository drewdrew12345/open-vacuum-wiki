"""Availability of saved evidence, separate from the append-only source descriptions.

Run with EVIDENCE_DIR set to the complete store. The default prints counts. Use
--refresh to update the saved-copy inventory, then review the diff before committing.
Site builds use the committed inventory even on machines with no local evidence.
"""
import argparse
from collections import Counter
import os
from pathlib import Path

import yaml

import sources

STATUS = "data/sources/known-copy-status.yaml"


def read(root):
    path = Path(root) / STATUS
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def visible(doc, status):
    """Keep an explicitly withdrawn alias out of pages, search and listing matches."""
    if not isinstance(doc, dict) or not doc.get("aliases"):
        return doc
    rules = status.get("withdrawn_aliases", {}).get(doc.get("id"), [])
    if not rules:
        return doc
    return {**doc, "aliases": [a for a in doc["aliases"] if not any(
        (a.get("src"), a.get("v")) == (r["source"], r["value"]) for r in rules)]}


def mark(registry, status):
    for key, digest in status.get("missing", {}).items():
        if key not in registry or registry[key].get("sha256") != digest:
            raise ValueError(f"Stale saved-copy record for {key}")
        registry[key]["copy_missing"] = True


def inventory(registry, store):
    folder = Path(store) / "by-sha256"
    files = {p.name for p in folder.iterdir() if p.is_file()}
    if not files:
        raise ValueError("The evidence store is empty")
    return {k: item["sha256"] for k, item in registry.items() if item["sha256"] not in files}


def report(doc, missing):
    """Count actual quote-bearing claims separately from references and source lists."""
    totals = Counter()

    def visit(node):
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            if node.get("src") in missing and "quote" in node:
                totals["claims" if "v" in node else "references"] += 1
            for key, value in node.items():
                if key == "sources" and isinstance(value, list):
                    totals["listed"] += sum(isinstance(x, str) and x in missing for x in value)
                elif isinstance(value, (dict, list)):
                    visit(value)
    visit(doc)
    if any(totals.values()):
        totals["records"] = 1
        totals["records_with_claims"] = int(bool(totals["claims"]))
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    root = Path(sources.ROOT)
    status = read(root)
    missing = inventory(sources.load_sources(root), os.environ["EVIDENCE_DIR"])
    print(len(missing), "source IDs with", len(set(missing.values())), "absent files")
    totals = {}
    for path in (root / "data").rglob("*.yaml"):
        if {"sources", "sources-auto"}.intersection(path.relative_to(root).parts) or path.name in ("sources.yaml", "source-archives.yaml"):
            continue
        doc = yaml.load(path.read_bytes(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        if not isinstance(doc, dict):
            continue
        group = doc.get("tier", "A") if doc.get("kind") == "model" else doc.get("kind")
        totals.setdefault(group, Counter()).update(report(doc, missing))
    for group, counts in totals.items():
        if counts["records"]:
            print(group, dict(counts))
    if args.refresh:
        status["missing"] = missing
        (root / STATUS).write_text(yaml.safe_dump(status, sort_keys=True, width=200), encoding="utf-8")


if __name__ == "__main__":
    main()
