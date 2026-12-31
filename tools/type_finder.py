#!/usr/bin/env python3
"""Find a quote that proves a model page's machine type in the maker's documents it already cites.

Tries, in this order, every form of evidence verify_quotes.py accepts without a second reading:

  page title        the maker's own product page names this model and the type in its title
  line N            one line of a maker's document holds the model number and the type
  line N and title  the document's title names the type and line N lists the model number
  lines N and M     a one-model document gives the model number on line N and the type, as a short name, on line M

A title that fits two types ("Wet and dry vacuum cleaner") counts only with a line that settles it: `page title and
line M`, or `line N, title and line M`. A candidate counts only when verify_quotes.py accepts it. Any text that names a
type other than the page's is left out. It never changes a page's type.

  EVIDENCE_DIR=... python3 tools/type_finder.py [MODEL_ID...]           # print what it finds; all pages without ids
  EVIDENCE_DIR=... python3 tools/type_finder.py --write [MODEL_ID...]   # add type_basis to Tier A pages that lack one
"""
import argparse
import glob
import os
import re
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import copycheck
import sources
import verify_quotes as quotes
import yaml

_WORDS = re.compile(r"(?i)[ -]?(?:vac(?:uum)?s?(?: cleaners?)?|mops?)(?![a-z])")
_ASIDE = re.compile(r"(?i)\bout of 5\b|\brated\b|\breviews?\b|\b\d+ ?pcs\b|\bpurchase\b")  # a rating, or an offer of something else
_REG = _CATALOG = None


def phrase(text, typ):
    """The words of this text that name the type, as printed, or None."""
    for word in sorted(quotes.FORM_WORDS.get(typ, ()), key=len, reverse=True):
        if word in quotes._TITLE_WEAK:
            continue
        m = re.search(r"(?i)(?<![a-z0-9])" + re.escape(word) + ("" if word == "robotic" else "s?") + r"(?![a-z0-9])", text)
        if m:
            more = _WORDS.match(text, m.end())
            return text[m.start():more.end() if more else m.end()]
    m = quotes._TITLE_FLOOR_MOP.search(text) if typ == "wet_clean" else quotes._TITLE_CARPET.search(text) if typ == "carpet_cleaner" else None
    return m[0] if m else None


def close(line, codes, words, most=6):
    """True when the model number and the type words stand within a few words of each other in the line."""
    said = line.find(words)
    for code in codes:
        for m in re.finditer(r"[\s+\-]*".join(map(re.escape, quotes._squash(code))), line, re.I):
            between = line[m.end():said] if m.end() <= said else line[said + len(words):m.start()]
            if len(between.split()) <= most and not re.search(r"[.;!?] ", between):
                return True
    return False


def candidates(doc, data, lines, source_type):
    """Yield (loc, quote, value) that may prove doc's type from one maker's document."""
    typ, codes = doc["type"], quotes._codes(doc)
    plain = lambda text: quotes.title_types(text)[1] == {typ} == quotes.title_types(text)[0]
    titles = [t for t in quotes.maker_titles(data) if plain(t) and phrase(t, typ)]
    if data[:4] != b"%PDF":
        for title in titles:
            yield "page title", title, phrase(title, typ)
    coded = [(n, line) for n, line in enumerate(lines, 1) if any(quotes.contains_code(line, c) for c in codes)
             and len(line.split()) <= copycheck.QUOTE_FAIL and "://" not in line
             and not quotes._TITLE_PARTS.search(line) and not _ASIDE.search(line)]
    coded.sort(key=lambda c: len(c[1].split()))  # "Model No. 9595" says it better than a sentence does
    for n, line in coded:
        if plain(line) and phrase(line, typ) and close(line, codes, phrase(line, typ)):
            yield f"line {n}", line, phrase(line, typ)
    coded = [(n, line) for n, line in coded if not re.search(r"(?i)\bfor\b", line)]  # "Main Brush Cover for Saros 10"
    for title in titles:
        for n, line in coded:
            yield f"line {n} and title", line, phrase(title, typ)
    # "Bagless Upright Vacuum" on the cover, not a sentence or "Using Your Vacuum in Upright Mode" later on
    named = [m for m, line in enumerate(lines[:120], 1) if len(line.split()) <= 8 and plain(line) and phrase(line, typ)
             and not re.search(r"(?i)[.?!:]\s*$|\b(?:for|than|modes?|using)\b", line)][:6]
    for m in named:
        for n, line in coded[:3]:
            if m != n:
                yield f"lines {n} and {m}", line, phrase(lines[m - 1], typ)
    if typ == "upright" and doc.get("brand") == "bissell" and source_type == "oem_web":
        for n, line in coded:
            if line == f"Model No. {doc['model_number']['v']}":
                yield f"product data category, model line {n}", "Upright Vacuums", "Upright Vacuums"
    every = quotes.maker_titles(data)
    others = set().union(*(quotes.title_types(t)[1] for t in every)) - {typ}
    if not others or others & quotes._TITLE_OUTRANKS:
        return
    top = quotes.heading_line(data)
    settling = [m for m, line in enumerate(lines, 1) if len(line.split()) <= copycheck.QUOTE_FAIL and m >= top
                and quotes._settles(line, typ, others, doc.get("brand"))
                and not ("handheld" in others and re.search(r"(?i)\bhand\b", line))][:4]
    for title in every:
        if typ not in quotes.title_types(title)[0] or not phrase(title, typ):
            continue
        for m in settling:
            if data[:4] != b"%PDF":
                yield f"page title and line {m}", title, phrase(title, typ)
            for n, _line in coded[:4]:
                yield f"line {n}, title and line {m}", lines[n - 1], phrase(title, typ)


def find(doc, reg, catalog, limit=60):
    """A type_basis verify_quotes.py accepts, or None. The document that proves the model number comes first."""
    first = (doc.get("model_number") or {}).get("src")
    slim = {k: doc[k] for k in ("id", "kind", "tier", "brand", "type", "model_number", "aliases") if k in doc}
    cache = {}
    for sid in sorted(dict.fromkeys(doc.get("sources") or []), key=lambda s: s != first):
        entry = reg.get(sid) or {}
        if not quotes._MAKER_SOURCE.match(str(entry.get("source_type") or "")) or not entry.get("sha256"):
            continue
        data = quotes.evidence_bytes(entry["sha256"], cache)
        if not data or data[:1] in b"{[":
            continue
        for tried, (loc, quote, value) in enumerate(candidates(doc, data, quotes.extract_lines(data), entry["source_type"])):
            if tried >= limit:
                break
            basis = {"v": value, "src": sid, "loc": loc, "quote": quote, "conf": "high"}
            fails = []
            quotes.check_page({**slim, "type_basis": basis, "sources": [sid]}, reg, cache, fails, catalog=catalog)
            if not any(field == "type_basis" for _page, field, _reason in fails):
                return basis
    return None


def _start():
    global _REG, _CATALOG
    _REG, _CATALOG = sources.load_sources(include_auto=True), quotes.load_brand_catalog(".")


def _one(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    doc = yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    if doc.get("type_basis") or doc.get("tier", "A") == "C" or doc.get("type") in (None, "unknown"):
        return path, doc["id"], None, None
    basis = find(doc, _REG, _CATALOG)
    if not basis:
        return path, doc["id"], False, None
    # Editing a page rechecks all its quotes, so leave a page whose old quotes already fail.
    fails = []
    quotes.check_page({**doc, "type_basis": basis}, _REG, {}, fails, base_doc=doc, catalog=_CATALOG)
    return path, doc["id"], basis, [f"{field}: {reason}" for _page, field, reason in fails]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    paths = [glob.glob(f"data/models/*/{i}.yaml")[0] for i in args.ids] or sorted(glob.glob("data/models/*/*.yaml"))
    count = {"added": 0, "old quote fails": 0, "nothing found": 0}
    with Pool(min(8, os.cpu_count() or 1), _start) as pool:
        for path, ident, basis, fails in pool.imap(_one, paths, chunksize=8):
            if basis is None:
                continue
            key = "nothing found" if not basis else "old quote fails" if fails else "added"
            count[key] += 1
            print(ident, key, *([basis["loc"], basis["v"], basis["src"], basis["quote"].strip()] if basis else []), *(fails or [])[:2], sep="\t")
            if args.write and key == "added":
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                block = yaml.safe_dump({"type_basis": basis}, sort_keys=False, allow_unicode=True, width=10**9)
                new, done = re.subn(r"(?m)^type: .*\n", lambda m: m[0] + block, text, count=1)
                old = yaml.safe_load(text)
                assert done == 1 and yaml.safe_load(new) == {**old, "type_basis": basis}, path
                with open(path, "w", encoding="utf-8") as f:
                    f.write(new)
    print(count, file=sys.stderr)


if __name__ == "__main__":
    main()
