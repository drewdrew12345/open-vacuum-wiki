#!/usr/bin/env python3
"""Which vacuums a part fits: the maker's own page for one part, with its "Compatible with" list of model numbers.

Shark's store prints the part's name, its number and, under "Product Details", every model it fits:

  Foam & Felt Filter Kit                             the heading
  Model: XFF350                                      line N
  Compatible with:
  CU500, NV350E, NV351, NV352, ...                   the fit list, line M

A claim with the loc `line N, fit list line M` supports the part number of a consumable or part. The quote is line N.
The model must stand in the list exactly as the page's own number does: "NV350E" does not cover the NV350.
A part page that asks the buyer to check something first ("Please check the date code") supports nothing, because
two parts then share one list. verify_quotes.py calls `problems` for every such claim.

  EVIDENCE_DIR=... python3 tools/part_pages.py MODEL_ID...           # print the parts the saved pages offer
  EVIDENCE_DIR=... python3 tools/part_pages.py --write MODEL_ID...   # add the ones the page lacks
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FIELD = re.compile(r"(consumables|parts)\[(\d+)\]\.part_number\Z")
_LOC = re.compile(r"line (\d+), fit list line (\d+)\Z")
_NUMBER = re.compile(r"Model:\s+([A-Z0-9][A-Z0-9-]{3,})")
_FITS = re.compile(r"(?i)\s*compatible with:?\s*(.*)")
_CODE = re.compile(r"(?=\w*\d)(?=\w*[A-Za-z])\w{4,}")
# The buyer has to look at the vacuum first, so the list alone does not settle the fit.
_CHECK_FIRST = re.compile(r"(?i)please (?:check|confirm|verify|remove)|not compatible|confirm compatib|date code|serial number|rating (?:label|voltage)|if your (?:current|vacuum|unit)")
# The part's name has to end in one of these, so "Filter Cover" and "Brushroll Door" are neither a filter nor a brush roll.
_KINDS = (
    (r"filters?(?: kit| assembly)?", "consumables", "filter"),
    (r"(?:mop|microfiber|disposable|hard floor) pads?(?: \d+ ct)?", "consumables", "mop_pad"),
    (r"(?:brush ?roll|soft roller)", "parts", "brush_roll"),
    (r"side brush(?:es)?(?: \d+)?", "parts", "other"),
    (r"battery(?: pack)?(?: \d+e)?", "parts", "battery"),
    (r"bristle strip", "parts", "other"),
)


def fit_loc(loc):
    m = _LOC.fullmatch(str(loc or ""))
    return (int(m[1]), int(m[2])) if m else None


def name(heading):
    """The heading without trademark signs, invisible characters and the maker's name in front."""
    text = " ".join(re.sub(r"[®™©\u200b-\u200d\ufeff]", "", heading).split())
    return re.sub(r"(?i)^shark ", "", text)


def kind(heading):
    """(list on the page, kind or category) for a part's heading, or None for anything we do not file."""
    text = " ".join(re.sub(r"[^a-z0-9]+", " ", name(heading).casefold()).split())
    return next(((group, what) for pattern, group, what in _KINDS if re.search(rf"(?:^|\s){pattern}\Z", text)), None)


def fit_codes(lines, m):
    """The model numbers of the fit list on line m, or None when the line is no plain list of numbers."""
    here = _FITS.fullmatch(lines[m - 1])
    listed = here[1] if here else lines[m - 1] if m > 1 and (above := _FITS.fullmatch(lines[m - 2])) and not above[1] else ""
    codes = [c for c in re.split(r"[,;\s]+|\.(?=\s|\Z)", listed) if c]
    return codes if codes and all(_CODE.fullmatch(c) for c in codes) else None


def own_numbers(doc):
    rows = [doc.get("model_number")] + list(doc.get("covered_model_numbers") or [])
    return {str(r["v"]).casefold() for r in rows if isinstance(r, dict) and r.get("v") is not None}


def page_problem(lines, rows, n, m):
    """Why this is not one part's page with a plain fit list, or None."""
    import dom_lint
    if not 1 <= n < m <= len(lines) or len(rows) != len(lines):
        return "fit list line numbers do not fit the extracted document"
    heads = [i for i, row in enumerate(rows, 1) if "h1" in row[1]]
    if len(heads) != 1 or heads[0] != n - 1:
        return "the part number does not stand right under the page's one main heading"
    if not kind(lines[n - 2]):
        return "the heading does not name a part we file"
    if any(dom_lint.context_violation(set(rows[k - 1][1]), allow_own=False) for k in (n, m)):
        return "the part number or the fit list is not in the visible body of the page"
    numbers = {got[1] for line in lines if (got := _NUMBER.fullmatch(line.strip()))}
    if len(numbers) != 1 or not _NUMBER.fullmatch(lines[n - 1]):
        return "the page does not print exactly one part number"
    if fit_codes(lines, m) is None:
        return "the fit list is not a plain list of model numbers"
    if any(_CHECK_FIRST.search(line) for line in lines):
        return "the page asks the buyer to check something before ordering"
    return None


def problems(field, claim, doc, data, lines, rows, others, source, source_type):
    """Reasons this part page does not prove the claim. Empty when it does. `rows` is dom_lint.index_document(data)[0]."""
    at = FIELD.match(field)
    if not at:
        return ["a fit list can only support the part number of a consumable or part"]
    if source_type != "oem_web" or not data or data[:4] == b"%PDF" or not str(source).startswith(f"{doc.get('brand')}-"):
        return ["a fit list needs the maker's own page for the part"]
    n, m = fit_loc(claim.get("loc"))
    why = page_problem(lines, rows, n, m)
    if why:
        return [why]
    if claim.get("quote") != lines[n - 1]:
        return ["the part number line does not match the stored quote"]
    number = _NUMBER.fullmatch(lines[n - 1])[1]
    if str(claim.get("v")) != number:
        return [f"the page prints {number}, the claim records {claim.get('v')}"]
    if number.casefold() in {str(code).casefold() for code in others}:
        return ["the part number is another vacuum's model number"]
    if not own_numbers(doc) & {c.casefold() for c in fit_codes(lines, m)}:
        return ["the fit list does not name this model"]
    entry = (doc.get(at[1]) or [])[int(at[2])]
    if (at[1], entry.get("kind") or entry.get("category")) != kind(lines[n - 2]):
        return ["the entry is filed as another kind of part than the page's heading names"]
    return []


def find(doc, pages, others):
    """[(list, entry)] for the parts whose saved pages name this model. `pages` is {source key: (bytes, lines, rows)}."""
    out = []
    for source, (data, lines, rows) in sorted(pages.items()):
        spots = [(n, m) for n in range(2, min(6, len(lines)) + 1) if _NUMBER.fullmatch(lines[n - 1])
                 for m in range(n + 1, len(lines) + 1) if fit_codes(lines, m)][:1]
        for n, m in spots:
            if page_problem(lines, rows, n, m) or not own_numbers(doc) & {c.casefold() for c in fit_codes(lines, m)}:
                continue
            group, what = kind(lines[n - 2])
            number = _NUMBER.fullmatch(lines[n - 1])[1]
            if number.casefold() in {str(code).casefold() for code in others}:
                continue
            claim = {"v": number, "src": source, "loc": f"line {n}, fit list line {m}", "quote": lines[n - 1], "conf": "high",
                     "note": "The part's own page lists this model under \"Compatible with\"."}
            title = {"name": name(lines[n - 2])}
            out.append((group, {"kind": what, **title, "part_number": claim} if group == "consumables" else {**title, "category": what, "part_number": claim}))
    return out


def missing(doc, found):
    """The parts whose numbers the page does not print yet. A kind the page already has a number for is left alone."""
    import yaml
    import store_records
    known = yaml.safe_dump([doc.get(k) for k in ("attachments", "consumables", "parts")])
    return [(g, e) for g, e in store_records.missing(doc, found) if not re.search(rf"(?<![A-Z0-9]){re.escape(e['part_number']['v'])}(?![A-Z0-9])", known)]


def main(argv=None):
    import yaml
    import box_list
    import dom_lint
    import sources
    import store_records
    import verify_quotes as quotes
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="add the parts the page lacks")
    parser.add_argument("ids", nargs="+", metavar="MODEL_ID")
    args = parser.parse_args(argv)
    registry, catalog = sources.load_sources(include_auto=True), quotes.load_brand_catalog(sources.ROOT)
    paths = {f[:-5]: os.path.join(folder, f) for folder, _dirs, files in os.walk(os.path.join(sources.ROOT, "data", "models")) for f in files}
    pages = {}
    for ident in args.ids:
        if ident not in paths:
            parser.error(f"no model page {ident}")
        with open(paths[ident], encoding="utf-8") as stream:
            text = stream.read()
        doc = yaml.safe_load(text)
        if doc["brand"] not in pages:
            pages[doc["brand"]] = {k: (data, quotes.extract_lines(data), dom_lint.index_document(data)[0]) for k, q in registry.items()
                                   if k.startswith(doc["brand"] + "-part-") and q.get("source_type") == "oem_web" and (data := quotes.evidence_bytes(q.get("sha256"), {}))}
        found = find(doc, pages[doc["brand"]], quotes.other_brand_codes(doc, catalog))
        new = missing(doc, found)
        for group, e in found:
            print(ident, group, e["name"], e["part_number"]["v"], "" if (group, e) in new else "(page has one)", sep="\t")
        if args.write and new:
            text = store_records.add(text, new)
            for source in dict.fromkeys(e["part_number"]["src"] for _g, e in new):
                text = box_list.insert(text, source, {})
            with open(paths[ident], "w", encoding="utf-8") as stream:
                stream.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
