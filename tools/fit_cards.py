#!/usr/bin/env python3
"""Replacement parts ECOVACS sells by name, each with its own "Compatible with" line.

ECOVACS puts accessory cards on its product and store pages. A card is three neighbouring lines, in one of two orders:

  Antibacterial* Dust Bag for X9/X8/T80 OMNI/T30C            name, line N
  Compatible with X9 PRO OMNI/X8 PRO OMNI/T80 OMNI/T30C      fit line, line M
  $24.99                                                     price

  Compatible with T80 OMNI/T30C                              fit line, line M
  ARClean Anti-Tangle Side Brush for T80 OMNI/T30C           name, line N
  $14.99                                                     price

In the second order up to six selling points may stand between the name and the price when "LEARN MORE" follows the price.

A claim with the loc `line N, fits line M` supports the replacement_name of a consumable or part; no part number is
printed. The quote is line N. One entry of the fit line must be this robot's name in full, whatever the page is about:
"X9", "X9/X8 Series" and "T50 Family" do not cover the X9 PRO OMNI. Kits, bundles, covers and cleaning solution are not filed,
nor is a card named only "Main Brush": the name is what the reader orders by.
verify_quotes.py calls `problems` for every claim with such a loc.

  EVIDENCE_DIR=... python3 tools/fit_cards.py MODEL_ID...           # print the parts the saved pages offer
  EVIDENCE_DIR=... python3 tools/fit_cards.py --write MODEL_ID...   # add the kinds the page lacks
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

BRAND = "ecovacs"
SOURCES = {"oem_web", "mfr_product_page_auto"}
FIELD = re.compile(r"(consumables|parts)\[(\d+)\]\.replacement_name\Z")
_LOC = re.compile(r"line (\d+), fits line (\d+)\Z")
_FITS = re.compile(r"(?i)compatible with (.+?)\.?\Z")
_PRICE = re.compile(r"(?:US|AU)?[$£€] ?\d+\.\d\d|AUD ?\d+\.\d\d")
_NOT = re.compile(r"(?i)\b(?:not|except|excluding|without)\b")
_SKIP = re.compile(r"(?i)\b(?:kits?|bundle|solution|freshener|cover|cleaner|capsule)\b|\+ ")
_KINDS = (
    (re.compile(r"(?i)\bdust bags?\b"), "consumables", "bag"),
    (re.compile(r"(?i)\bfilters?\b"), "consumables", "filter"),
    (re.compile(r"(?i)\bmop(?:ping)? pads?\b|\broller mop\b|\bmop for\b"), "consumables", "mop_pad"),
    (re.compile(r"(?i)\b(?:main|rubber) brush\b"), "parts", "brush_roll"),
    (re.compile(r"(?i)\bside brush(?:es)?\b"), "parts", "other"),
    (re.compile(r"(?i)\breplaceable cleaning tank\b"), "parts", "other"),
)


_CALLED = {"bag": "Dust bag", "filter": "Filter", "mop_pad": "Mopping pad", "brush_roll": "Main brush", "other": "Side brush"}


def called(title, what):
    """Our plain name for the part a card names."""
    return "Roller mop" if re.search(r"(?i)roller mop", title) else "Cleaning tank" if re.search(r"(?i)cleaning tank", title) else _CALLED[what]


def card_loc(loc):
    m = _LOC.fullmatch(str(loc or ""))
    return (int(m[1]), int(m[2])) if m else None


def plain(text):
    """A robot's name without the maker's words: "DEEBOT N8+" and "N8 PLUS" are one name."""
    text = re.sub(r"[®™\u200b-\u200d\ufeff]", "", str(text or "")).replace("+", " plus ")
    return " ".join(re.sub(r"(?i)\b(?:ecovacs|deebot)\b", " ", text).casefold().split())


def kind(name):
    """(list on the page, kind or category) for a card's name, or None for kits, solutions and covers, and for a bare
    "Main Brush", which several different parts are called."""
    return None if _SKIP.search(name) or not re.search(r"\b[A-Z]{1,4}\d", name) else next(((group, what) for pattern, group, what in _KINDS if pattern.search(name)), None)


def fits(line):
    """The robots a fit line names, or an empty set when it is no plain list."""
    m = _FITS.fullmatch(line.strip())
    return {plain(part) for part in re.split(r"/|, ", m[1]) if plain(part)} if m and not _NOT.search(line) else set()


def own_names(doc):
    return {plain(value) for value in ((doc.get("model_number") or {}).get("v"), doc.get("name")) if plain(value)}


def _price_below(lines, n):
    """The price of the card whose name is line n: right below it, or under up to six selling points when "LEARN MORE" follows."""
    for k in range(n, min(n + 7, len(lines) - 1)):
        text = lines[k].strip()
        if _PRICE.match(text):
            return text if k == n or lines[k + 1].strip().upper() == "LEARN MORE" else None
        if fits(text) or text.upper() == "LEARN MORE" or kind(text):
            return None
    return None


def card(lines, n, m):
    """True when lines n and m are the name and the fit line of one card, with the price right below."""
    if not 1 <= min(n, m) or max(n, m) >= len(lines) or abs(n - m) != 1:
        return False
    text = [line.strip() for line in lines[min(n, m) - 1:max(n, m) + 1]]
    if n == m + 1 and (price := _price_below(lines, n)):
        text[2] = price
    return bool(_PRICE.match(text[2]) and fits(lines[m - 1]) and not _PRICE.match(text[1]) and not fits(lines[n - 1]))


def problems(field, claim, doc, data, lines, rows, source, source_type):
    """Reasons this card does not prove the claim. Empty when it does. `rows` is dom_lint.index_document(data)[0]."""
    import dom_lint
    at = FIELD.match(field)
    if not at:
        return ["a card without a part number can only support the listed name of a consumable or part"]
    if doc.get("brand") != BRAND or source_type not in SOURCES or not data or data[:4] == b"%PDF" or not str(source).startswith(BRAND + "-"):
        return ["a fit card needs one of ECOVACS's own pages"]
    n, m = card_loc(claim.get("loc"))
    if len(rows) != len(lines) or not card(lines, n, m):
        return ["the two lines are not the name and the fit line of one card with a price"]
    name = lines[n - 1]
    if claim.get("quote") != name or claim.get("v") != " ".join(name.split()):
        return ["the name line does not match the claim"]
    if any(dom_lint.context_violation({flag for flag in rows[k - 1][1] if not re.fullmatch(r"h[1-6]", flag)}, allow_own=True) for k in (n, m)):
        return ["the card is not in the visible body of the page"]
    if not own_names(doc) & fits(lines[m - 1]):
        return ["the fit line does not name this robot in full"]
    entry = (doc.get(at[1]) or [])[int(at[2])]
    if (at[1], entry.get("kind") or entry.get("category")) != kind(name):
        return ["the entry is filed as another kind of part than the card names"]
    return []


def _rank(offer):
    """The US store first, then the robot's own filter before the dock's cotton one, a single pack, and the shortest name last."""
    price, name = offer[0], offer[1]
    return (not price.startswith("$"), "cotton" in name.casefold(), bool(re.search(r"(?i)\b(?:[4-9]|\d\d) ?pcs", name)), bool(re.search(r"(?i)\d ?pcs", name)), -len(name), name, offer[2:4])


def find(doc, pages):
    """[(list, entry)], one per kind of part. `pages` yields (source key, lines, store)."""
    best = {}
    for source, lines, store in pages:
        for m, line in enumerate(lines, 1):
            if "ompatible with" not in line or not own_names(doc) & fits(line):
                continue
            for n in (m - 1, m + 1):
                filed = kind(lines[n - 1]) if card(lines, n, m) else None
                if filed:
                    title = " ".join(lines[n - 1].split())
                    offer = (_price_below(lines, n) if n > m else lines[m].strip(), title, source, n, m, store, lines[n - 1])
                    slot = (*filed, called(title, filed[1]) if filed[1] == "other" else "")  # a side brush and a cleaning tank are two parts
                    best[slot] = min(best.get(slot, offer), offer, key=_rank)
    out = []
    for (group, what, _name), (_price, title, source, n, m, store, quote) in sorted(best.items()):
        entry = {"kind" if group == "consumables" else "category": what, "name": called(title, what)}
        entry["replacement_name"] = {"v": title, "src": source, "loc": f"line {n}, fits line {m}", "quote": quote, "conf": "high",
                                     "note": f"ECOVACS's {store} store lists this robot under \"Compatible with\"."}
        out.append((group, entry))
    return out


def store(url):
    """US, UK or AU from the address of the saved page."""
    m = re.search(r"ecovacs\.com/([a-z]{2})(?:/|\Z)", str(url))
    return {"us": "US", "uk": "UK", "au": "Australian", "ca": "Canadian"}.get(m[1] if m else "", "own")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("ids", nargs="+")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    import yaml
    import dom_lint
    import sources
    import store_records
    import verify_quotes as quotes
    pages = []
    for key, entry in sources.load_sources(include_auto=True).items():
        if key.startswith(BRAND + "-") and entry.get("sha256") and entry.get("source_type") in SOURCES and "ecovacs.com/" in str(entry.get("url")):
            data = quotes.evidence_bytes(entry["sha256"], {})
            if data and data[:4] != b"%PDF" and b"ompatible with" in data:
                pages.append((key, quotes.extract_lines(data), store(entry["url"]), data, entry["source_type"]))
    for page in args.ids:
        path = os.path.join("data", "models", BRAND, page + ".yaml")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        doc = yaml.safe_load(text)
        have = {(g, e.get("kind") or e.get("category")) for g in ("consumables", "parts") for e in doc.get(g) or []} - {("parts", "other")}
        named = " / ".join(str(e.get("name")).casefold() for e in doc.get("parts") or [])  # "other" holds several kinds, so go by name
        found = [(g, e) for g, e in find(doc, [p[:3] for p in pages]) if (g, e.get("kind") or e.get("category")) not in have
                 and not (e.get("category") == "other" and e["name"].casefold() in named)]
        for group, entry in found:
            print(page, group, entry.get("kind") or entry.get("category"), entry["replacement_name"]["v"], entry["replacement_name"]["src"], sep="\t")
        if args.write and found:
            text = store_records.add(text, found)  # made first: opening the file empties it
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)


if __name__ == "__main__":
    main()
