#!/usr/bin/env python3
"""Which BISSELL machines a part fits: the part's own page on bissell.com, whose description lists series numbers.

  Brush Roll for Select Pet Hair Eraser Vacuums              the page's one main heading, line N - 1
  Model No. 1616277                                          line N

The saved page does not print the description as a line. It is in the page's data, under the same product number:

  {"id":"1616277", ..., "longDescription":"<p>Brush Roll for select Pet Hair Eraser Vacuum Cleaners including
   Series - 2281, 2475, 2461, 2790, 27909.</p> ..."}

A claim with the loc `line N, part data series 2281` supports the part number of a consumable or part. The quote is
line N. One sentence of the description must list this page's exact model number after "Series" or "Model", or before
"series". A series number stands for the model of that number: 2281 does not cover 2281F or 22811. A name alone ("Select
CrossWave") proves nothing, and a sentence with "not" or "except" is not read. Most copies come from the Wayback Machine.
verify_quotes.py calls `problems` for every such claim.

  EVIDENCE_DIR=... python3 tools/series_lists.py MODEL_ID...           # print the parts the saved pages offer
  EVIDENCE_DIR=... python3 tools/series_lists.py --write MODEL_ID...   # add the ones the page lacks
"""
import argparse
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FIELD = re.compile(r"(consumables|parts)\[(\d+)\]\.part_number\Z")
_LOC = re.compile(r"line (\d+), part data series ([0-9A-Z]+)\Z")
_NUMBER = re.compile(r"Model No\. ([0-9A-Z]{4,8})")
_ADDRESS = re.compile(r"(?:https://web\.archive\.org/web/\d{14}(?:id_)?/)?https://www\.bissell\.com(?::443)?/en-us/product/(?:[^/?#]*-)?([0-9A-Z]{4,8})\.html\Z")
# Keep the letter in e.g. 86T3 and 18P03. Do not strip variant markers, even mid-list.
_ADJACENT = r"[\w+＋‐‑‒–—−-]"
_TOKEN = r"(?:\d{4,5}[A-Z]?|\d{2}[A-Z]\d{1,2})"
# A slash can separate complete model numbers, but /1 is a suffix.
_CODE = (_TOKEN + rf"(?!{_ADJACENT}|\.\d|\s*[\[(]?\s*(?:[+＋]|(?i:plus|pro)\b))"
         + rf"(?!\s*/(?!\s*{_TOKEN}(?!{_ADJACENT}))|\s+[‐‑‒–—−-]\s*\d)")
_JOIN = r"(?:\s*(?:,|&|/|\band\b|\bor\b))+\s*"
_LISTS = (
    re.compile(rf"\b(?i:series|models?)\b(?:\s*(?i:series|numbers?|#))?\s*(?:[-–:]|(?i:(?<=series),))?\s*({_CODE}(?:\s+(?i:series))?(?:{_JOIN}{_CODE}(?:\s+(?i:series))?)*)(?![\w-])"),
    re.compile(rf"(?<!{_ADJACENT})({_CODE}(?:{_JOIN}{_CODE})*)\s+(?i:series)\b"),
)
# A model mentioned as an exception, contrast or instruction to order another
# item does not establish fit, even when the format of the model list is valid.
_VOID = re.compile(
    r"\b(?:not|except|exceptions?|exclude[sd]?|excluding|incompatible|unless|without|never|serial|instead"
    r"|all but|other than|no longer|unlike|cannot|different|(?:and|or) (?:earlier|later|newer|older)"
    r"|order (?:a |the )?(?:replacement )?(?:part|item)|call\b.*\bto order)\b|n['’]t\b", re.I)
_KINDS = tuple((re.compile("(?i)" + pattern), group, kind, label) for pattern, group, kind, label in (
    (r"\bfilter pack\b", "consumables", "filter", "Filter pack"),
    (r"\bpre.?motor (?:foam )?filter\b", "consumables", "filter", "Pre-motor filter"),
    (r"\bpost.?motor (?:hepa )?filter\b", "consumables", "filter", "Post-motor filter"),
    (r"\bfilters?\b", "consumables", "filter", "Filter"),
    (r"\bpump belt\b", "consumables", "belt", "Pump belt"),
    (r"\b(?:brush )?belts?\b", "consumables", "belt", "Belt"),
    (r"\bbrush ?rolls?\b", "parts", "brush_roll", "Brush roll"),
    (r"\bmop pads?\b", "consumables", "mop_pad", "Mop pads"),
    (r"\bvacuum bags?\b|^(?:dust )?bags?(?: \(\d+ pack\))?$", "consumables", "bag", "Vacuum bag"),
    (r"^battery(?: pack)?$", "parts", "battery", "Battery"),
    (r"\bclean (?:water )?tank\b", "parts", "solution_tank", "Clean water tank"),
    (r"\b(?:collection|dirty(?: water)?) tank\b", "parts", "recovery_tank", "Dirty water tank"),
))
_NOT_THIS = re.compile(r"(?i)\b(?:cover|door|(?<!with )cap|latch|spring|screws?|gasket|seal|handle|bracket|holder|bundle|kit|end caps?|housing)\b")


def series_loc(loc):
    m = _LOC.fullmatch(str(loc or ""))
    return (int(m[1]), m[2]) if m else None


def kind(heading):
    """(list on the page, kind or category, our name) for a part's heading, or None for anything we do not file."""
    text = re.sub(r"[®™©\u200b-\u200d\ufeff]", "", heading)
    # Check the whole heading before cutting off “for …”. A storage bag may name a vacuum too.
    if re.match(r"(?i)^bags?\b", text) and not re.search(r"(?i)\b(?:vacuums?|canister|upright)\b", text):
        return None
    if re.match(r"(?i)^(?:battery|(?:dust )?bags?)\b", text) and re.search(
            r"(?i)\b(?:chargers?|charging|adapters?|cords?|storage|tools?|accessor(?:y|ies)|hoses?|attachments?|kits?|carry(?:ing)?)\b", text):
        return None
    text = re.split(r"\s*\bfor\s+[A-Z]|\s*(?<=[a-z])for\s+Select", text)[0]
    if _NOT_THIS.search(text):
        return None
    return next(((group, what, label) for pattern, group, what, label in _KINDS if pattern.search(text)), None)


def description(data, number):
    """The part's description as sentences, or [] when the page's data does not hold exactly one for this number."""
    text, found = data.decode("utf-8", "replace"), []
    for m in re.finditer(r'"longDescription":', text):
        try:
            value, _end = json.JSONDecoder(strict=False).raw_decode(text, m.end())
        except ValueError:
            continue
        ident = re.findall(r'"data":\{"currency":"[A-Z]{3}","id":"([^"]+)"', text[:m.start()])
        if isinstance(value, str) and value and ident and ident[-1] == number and value not in found:
            found.append(value)
    if len(found) != 1:
        return []
    body = re.sub(r"(?i)</(?:p|li|div|h\d|ul|td|tr)>|<br\s*/?>", "\n", " ".join(found[0].split()))
    blocks = [" ".join(html.unescape(re.sub(r"<[^>]+>", "", block)).split()) for block in body.split("\n")]
    return [s for block in blocks for s in re.split(r"(?<=[.!?])\s+", block) if s]


def series(data, number):
    """{model number} that the description lists by number."""
    out = set()
    for sentence in description(data, number):
        if not _VOID.search(sentence):
            for pattern in _LISTS:
                for m in pattern.finditer(sentence):
                    out |= set(re.findall(_CODE, m[1]))
    return out


def page_problem(url, data, lines, rows, n):
    """Why this is not one part's page, or None."""
    import dom_lint
    address = _ADDRESS.match(str(url or ""))
    if not address or not data or data[:4] == b"%PDF" or len(rows) != len(lines) or not 2 <= n <= len(lines):
        return "a list of series needs the part's own page on bissell.com"
    printed = _NUMBER.fullmatch(lines[n - 1])
    if [i for i, row in enumerate(rows, 1) if "h1" in row[1]] != [n - 1] or not printed:
        return "the part number does not stand right under the page's one main heading"
    if dom_lint.context_violation(set(rows[n - 1][1]), allow_own=False):
        return "the part number is not in the visible body of the page"
    if printed[1] != address[1]:
        return "the page's address and its number line give different parts"
    if not kind(lines[n - 2]):
        return "the heading does not name a part we file"
    if not description(data, printed[1]):
        return "the page's data holds no single description for this part"
    return None


def problems(field, claim, doc, data, lines, rows, others, url, source_type):
    """Reasons this part page does not prove the claim. Empty when it does. `rows` is dom_lint.index_document(data)[0]."""
    at = FIELD.match(field)
    if not at:
        return ["a list of series can only support the part number of a consumable or part"]
    if source_type != "oem_web" or doc.get("brand") != "bissell":
        return ["a list of series needs the maker's own page for the part"]
    n, number = series_loc(claim.get("loc"))
    if number != str((doc.get("model_number") or {}).get("v")):
        return ["the loc names another machine than this page's"]
    why = page_problem(url, data, lines, rows, n)
    if why:
        return [why]
    v = _NUMBER.fullmatch(lines[n - 1])[1]
    if claim.get("quote") != lines[n - 1] or str(claim.get("v")) != v:
        return ["the number line does not match the claim"]
    if number not in series(data, v):
        return ["the part's description does not list this machine's number"]
    if v in {str(code) for code in others}:
        return ["the part number is another machine's model number"]
    entry = (doc.get(at[1]) or [])[int(at[2])]
    if (at[1], entry.get("kind") or entry.get("category")) != kind(lines[n - 2])[:2]:
        return ["the entry is filed as another kind of part than the page's heading names"]
    return []


def find(doc, pages, others):
    """[(list, entry)] for the parts whose saved pages list this machine. `pages` is {source key: (url, data, lines, rows, n)}."""
    out, number = [], str((doc.get("model_number") or {}).get("v"))
    for key, (_url, data, lines, _rows, n) in sorted(pages.items()):
        v = _NUMBER.fullmatch(lines[n - 1])[1]
        if number not in series(data, v) or v in {str(code) for code in others} or v in {e["part_number"]["v"] for _g, e in out}:
            continue
        group, what, name = kind(lines[n - 2])
        claim = {"v": v, "src": key, "loc": f"line {n}, part data series {number}", "quote": lines[n - 1], "conf": "high",
                 "note": f"BISSELL's description of this part, in the page's data, lists the {number} series."}
        out.append((group, {"kind": what, "name": name, "part_number": claim} if group == "consumables" else {"name": name, "category": what, "part_number": claim}))
    return out


def load_pages(registry, read):
    """{source key: (url, data, lines, rows, number line)} for every saved part page that can prove a fit."""
    import dom_lint
    import verify_quotes as quotes
    out = {}
    for key, entry in registry.items():
        if not key.startswith("bissell-part-") or entry.get("source_type") != "oem_web" or not (data := read(key)):
            continue
        lines, rows = quotes.extract_lines(data), dom_lint.index_document(data)[0]
        n = next((i for i, line in enumerate(lines, 1) if _NUMBER.fullmatch(line)), 0)
        if not page_problem(entry.get("url"), data, lines, rows, n):
            out[key] = (entry["url"], data, lines, rows, n)
    return out


def main(argv=None):
    import yaml
    import box_list
    import device_lists
    import sources
    import store_records
    import verify_quotes as quotes
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="add the parts the page lacks")
    parser.add_argument("ids", nargs="+", metavar="MODEL_ID")
    args = parser.parse_args(argv)
    registry, catalog = sources.load_sources(include_auto=True), quotes.load_brand_catalog(sources.ROOT)
    pages = load_pages(registry, lambda key: quotes.evidence_bytes(registry[key].get("sha256"), {}))
    for ident in args.ids:
        path = os.path.join(sources.ROOT, "data", "models", "bissell", ident + ".yaml")
        if not os.path.exists(path):
            parser.error(f"no BISSELL model page {ident}")
        with open(path, encoding="utf-8") as stream:
            text = stream.read()
        doc = yaml.safe_load(text)
        found = find(doc, pages, quotes.other_brand_codes(doc, catalog))
        new = device_lists.missing(doc, found)
        for group, e in found:
            print(ident, group, e.get("kind") or e.get("category"), e["name"], e["part_number"]["v"], "" if (group, e) in new else "(page has one)", sep="\t")
        if args.write and new:
            text = store_records.add(text, new)
            for source in dict.fromkeys(e["part_number"]["src"] for _g, e in new):
                text = box_list.insert(text, source, {})
            with open(path, "w", encoding="utf-8") as stream:
                stream.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
