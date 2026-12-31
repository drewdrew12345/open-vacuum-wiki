#!/usr/bin/env python3
"""Order numbers on the accessory cards of the maker's own page for one machine (Numatic).

Numatic's product page ends in a list called "Available Kits and Accessories". Each card shows the item's name, and its
button holds the item's stock number, which the page does not print:

  <h5 class="jet-woo-product-title"><a href="...">12&#8243; TriTex Filter</a></h5>
  <a class="button" data-product_id="241" data-product_sku="604165" aria-label="Read more about “12" TriTex Filter”">

A claim with the loc `accessory card 241` can support three fields of one consumable or part: part_number (the quote is
the stock number), replacement_name (the quote is the card's name) and type_code (a bag code the name starts with). It passes only when
  - the source is the maker's own product page and its title is exactly this machine, or a pair such as "CV570 / CVD570" with it,
  - the card stands under that heading and its button repeats the card's name,
  - the name is a kind of part we file, and the entry is filed as that kind, and
  - every card claim of the entry points at the same card.
verify_quotes.py calls `problems` for every claim with such a loc.

  EVIDENCE_DIR=... python3 tools/accessory_cards.py MODEL_ID...           # print what the cards offer
  EVIDENCE_DIR=... python3 tools/accessory_cards.py --write MODEL_ID...   # add the ones the page lacks
"""
import argparse
import functools
import os
import re
import sys
from html.parser import HTMLParser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SOURCES = {"oem_web", "mfr_product_page_auto"}
HEADING = "available kits and accessories"
_LOC = re.compile(r"accessory card (\d+)\Z")
_FIELD = re.compile(r"(consumables|parts)\[(\d+)\]\.(part_number|replacement_name|type_code)\Z")
_LABEL = re.compile(r"(?:Read more about|Add to cart:?) “(.+)”\Z")
_NUMBER = re.compile(r"\d{6}\Z")
_BAG = re.compile(r"(NVM-\w+) \w+Flo Filter Bags\Z")
_KINDS = (
    (_BAG, "consumables", "bag"),
    (re.compile(r"(?:.+ )?Filter\Z|.*\b(?:HEPA Cartridge|HZ Cartridge Module)\Z"), "consumables", "filter"),
    (re.compile(r"(?:.+ )?Replacement Blade Set(?: for \w+)?\Z"), "consumables", "squeegee_blade"),
    (re.compile(r"\d+mm NuPad \w+\Z"), "consumables", "scrub_pad"),
    (re.compile(r"(?:.+ )?Battery\Z"), "parts", "battery"),
    (re.compile(r"(?i)\d+mm PadLoc Drive Board\Z"), "parts", "pad_driver"),
    (re.compile(r"\d+mm (?:Octo )?(?:Nyloscrub|Polyscrub|Ten-Tec)(?: Octo)? Brush\Z"), "parts", "other"),
)


def card_loc(loc):
    m = _LOC.fullmatch(str(loc or ""))
    return m and m[1]


def plain(text):
    """One spelling for the inch sign and for spaces: the button writes 12" where the card writes 12″."""
    return " ".join(re.sub(r"[″“”]", '"', str(text or "")).split())


def kind(name):
    """(list on the page, kind or category) for a card's name, or None for tools, kits and chargers."""
    return next(((group, what) for pattern, group, what in _KINDS if pattern.match(name)), None)


class _Cards(HTMLParser):
    """Collects (id, stock number, name) of each card between the accessories heading and the next heading."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open, self.label, self.title, self.name, self.found = False, None, None, None, []

    def handle_starttag(self, tag, attrs):
        held = dict(attrs)
        classes = (held.get("class") or "").split()
        if "elementor-icon-list-text" in classes or tag in ("h1", "h2", "h3", "h4"):
            self.label = [tag, ""]
        elif tag == "footer":
            self.open = False
        elif any(c.endswith("product-title") for c in classes):
            self.title, self.name = [tag, ""], None
        elif held.get("data-product_sku") is not None and held.get("data-product_id"):
            says = _LABEL.match(" ".join((held.get("aria-label") or "").split()))
            if self.open and self.name and says and plain(says[1]) == plain(self.name):
                self.found.append((held["data-product_id"], held["data-product_sku"].strip(), self.name))
            self.name = None

    def handle_data(self, data):
        for held in (self.label, self.title):
            if held:
                held[1] += data

    def handle_endtag(self, tag):
        if self.label and tag == self.label[0]:
            text = " ".join(self.label[1].split())
            self.open, self.label = text.casefold() == HEADING if text else self.open, None
        if self.title and tag == self.title[0]:
            self.name, self.title = " ".join(self.title[1].split()), None


@functools.lru_cache(maxsize=4)  # one page has many claims
def cards(data):
    """{card id: (stock number, name)} for the cards we could file. An id with two readings is left out."""
    if not data or data[:4] == b"%PDF":
        return {}
    parser = _Cards()
    parser.feed(data.decode("utf-8", "replace"))
    parser.close()
    held = {}
    for key, number, name in parser.found:
        held.setdefault(key, set()).add((number, name))
    return {key: next(iter(rows)) for key, rows in held.items() if len(rows) == 1}


def own_page(doc, data):
    """True when the page's title is exactly this machine, alone or as one of a pair of model numbers."""
    import verify_quotes as quotes
    code = (doc.get("model_number") or {}).get("v")
    for title in quotes.maker_titles(data) if code else ():
        halves = title.split(" / ")
        if quotes.names_exactly(title, code, doc.get("brand")) or len(halves) == 2 and str(code) in halves:
            return True
    return False


def problems(field, claim, doc, data, source, source_type):
    """Reasons this card does not prove the claim. Empty when it does."""
    at = _FIELD.match(field)
    if not at:
        return ["an accessory card can only support the number or name of a consumable or part"]
    if source_type not in SOURCES or not str(source).startswith(f"{doc.get('brand')}-"):
        return ["an accessory card needs the maker's own product page"]
    if not own_page(doc, data):
        return ["the page title is not exactly this model"]
    key = card_loc(claim.get("loc"))
    if key not in cards(data):
        return ["the page has no such accessory card"]
    number, name = cards(data)[key]
    entry = (doc.get(at[1]) or [])[int(at[2])]
    if (at[1], entry.get("kind") or entry.get("category")) != kind(name):
        return ["the entry is filed as another kind of part than the card names"]
    if {(c.get("src"), c.get("loc")) for c in entry.values() if isinstance(c, dict) and card_loc(c.get("loc"))} != {(source, claim.get("loc"))}:
        return ["the entry mixes two accessory cards"]
    bag = _BAG.match(name)
    want = {"part_number": (number if _NUMBER.match(number) else None, number), "replacement_name": (name, name),
            "type_code": (bag and bag[1], name)}[at[3]]
    if want[0] is None:
        return ["the card holds no usable stock number" if at[3] == "part_number" else "the card names no bag code"]
    if (claim.get("v"), claim.get("quote")) != want:
        return [f"the card gives {want[0]}, the claim records {claim.get('v')}"]
    return []


def find(doc, pages):
    """[(list, entry)] from the saved page with the most cards. `pages` is {source key: (bytes, retrieved or None)}."""
    best = []
    for source, (data, retrieved) in sorted(pages.items()):
        out, names = [], set()
        for key, (number, name) in cards(data).items() if own_page(doc, data) else ():
            filed = kind(name)
            if not filed or not _NUMBER.match(number) or plain(name) in names:
                continue  # two cards with one name and two numbers: the first is enough to order by
            names.add(plain(name))
            claim = {"src": source, "loc": f"accessory card {key}", "conf": "high", "note": "Numatic lists it under \"Available Kits and Accessories\" on this model's own page."}
            if retrieved:
                claim.update(method="data_layer", retrieved=retrieved)
            group, what = filed
            bag = _BAG.match(name)
            entry = {"kind": what} if group == "consumables" else {}
            entry["name"] = plain(name[bag.end(1):] if bag else name)
            if group == "parts":
                entry["category"] = what
            if bag:
                entry["type_code"] = {"v": bag[1], "quote": name, **claim}
            entry["part_number"] = {"v": number, "quote": number, **claim}
            entry["replacement_name"] = {"v": name, "quote": name, **claim}
            out.append((group, entry))
        best = max(best, out, key=len)
    return best


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("ids", nargs="+")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    import yaml
    import sources
    import store_records
    import verify_quotes as quotes
    reg = sources.load_sources(include_auto=True)
    for page in args.ids:
        path = os.path.join("data", "models", page.split("-")[0], page + ".yaml")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        doc = yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        pages = {}
        for key in doc.get("sources") or []:
            entry = reg.get(key) or {}
            data = entry.get("sha256") and entry.get("source_type") in SOURCES and quotes.evidence_bytes(entry["sha256"], {})
            if data:
                pages[key] = (data, str(entry.get("retrieved"))[:10] if doc.get("tier") == "B" else None)
        known = {str((e.get("part_number") or {}).get("v")) for g in ("consumables", "parts") for e in doc.get(g) or []}
        found = [(g, e) for g, e in find(doc, pages) if e["part_number"]["v"] not in known]
        for group, entry in found:
            print(page, group, entry.get("kind") or entry.get("category"), entry["part_number"]["v"], entry["replacement_name"]["v"], sep="\t")
        if args.write and found:
            text = store_records.add(text, found)  # made first: opening the file empties it
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)


if __name__ == "__main__":
    main()
