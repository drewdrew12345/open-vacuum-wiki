#!/usr/bin/env python3
"""A model's number and machine type, read from the maker's own support list for one kind of machine.

Shark's support site has one list per kind of machine. Each card on it is three lines:

  Upright Vacuums Support                            the page's one heading
  Select your model
  Showing 90 of 90                                   every card was loaded before saving
  ...
  Shark Navigator Lift-Away Speed Upright Vacuum     the card's product name
  ZU560                                              its lead number
  ZU560, ZU561, ZU562                                line N, every model number the card stands for

A claim with the loc `list line N` supports `model_number` or `type_basis`. The quote is line N, and this page's model
number must be one of the numbers on it. The heading gives the type. "Corded Vacuums" and "Cordless Vacuums" name no
type, so there the card's product name has to. A card whose product name fits another type supports no type: Shark files
its spray mop under Steam Mops. verify_quotes.py calls `problems` for every claim that cites such a list.

  EVIDENCE_DIR=... python3 tools/model_lists.py MODEL_ID...           # print what the saved lists prove
  EVIDENCE_DIR=... python3 tools/model_lists.py --write MODEL_ID...   # cite the lists for the number and the type
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FIELDS = ("model_number", "type_basis")
_LOC = re.compile(r"list line (\d+)\Z")
_SHOWING = re.compile(r"Showing (\d+) of (\d+)\Z")
_FIRST = 8  # the number line of the first card
_LONGEST = 300  # characters; schema/wiki.schema.yaml allows no longer quote
TYPES = {
    "Canister Vacuums": "canister",
    "Carpet Cleaners": "carpet_cleaner",
    "Handheld Vacuums": "handheld",
    "Robots": "robot",
    "Steam Mops": "steam_mop",
    "Upright Vacuums": "upright",
    "Wet & Dry Floor Cleaners": "wet_clean",
    "Wet/Dry Vacuums": "wet_dry",
}
NO_TYPE = ("Corded Vacuums", "Cordless Vacuums")


def is_list(source, brand):
    return str(source).startswith(f"{brand}-support-list-")


def list_loc(loc):
    m = _LOC.fullmatch(str(loc or ""))
    return int(m[1]) if m else None


def codes(line):
    """The model numbers of a card. "Show less" is the button that folds a long list again. None when the line holds prose."""
    found = [c.rstrip(".") for c in re.split(r"[,;\s]+", re.sub(r"Show less\Z", "", line)) if c.rstrip(".")]
    return found if found and all(re.fullmatch(r"(?=[\w-]*\d)[A-Z][\w-]+", c) for c in found) else None


def category(lines, rows):
    """The heading's kind of machine when this is a whole support list, or None."""
    heads = [i for i, row in enumerate(rows, 1) if "h1" in row[1]]
    if heads != [2] or len(rows) != len(lines) or len(lines) < _FIRST or lines[2] != "Select your model" or not lines[1].endswith(" Support"):
        return None
    count, name = _SHOWING.fullmatch(lines[3]), lines[1][:-len(" Support")]
    if not count or count[1] != count[2] or len(lines) < _FIRST + 3 * (int(count[1]) - 1):
        return None
    return name if name in TYPES or name in NO_TYPE else None


def card_lines(lines):
    """The line numbers that hold a card's model numbers."""
    return range(_FIRST, _FIRST + 3 * int(_SHOWING.fullmatch(lines[3])[1]), 3)


def card_type(name, heading):
    """(type, the words that say so) for a card, or None when its product name leaves room for another machine."""
    import verify_quotes as quotes
    # Every card is a machine, so "Stick Vacuum with Self-Cleaning Brushroll" is no listing for a brush roll.
    proved, maybe = quotes.title_types(re.sub(r"(?i)\bself-cleaning brushroll\b", "", name))
    if heading in NO_TYPE:
        if len(maybe) != 1 or proved != maybe:
            return None
        typ = next(iter(maybe))
        words = [w for w in quotes.FORM_WORDS[typ] if quotes.form_word_hit(name, w) and w.casefold() in name.casefold()]
        at = name.casefold().find(max(words, key=len).casefold()) if words else -1
        return (typ, name[at:at + len(max(words, key=len))]) if words else None
    typ = TYPES[heading]
    if typ in ("wet_dry", "wet_clean"):  # both are sold as "wet dry vacuums"; the heading tells them apart
        maybe = maybe - {"wet_dry", "wet_clean"}
    if typ == "steam_mop":
        words = {w.casefold() for w in re.findall(r"[A-Za-z]{3,}", re.sub(r"\w*\d\w*", " ", name))} - {"shark", "series"}
        if words and not re.search(r"(?i)\bsteam", name):  # "SC630 / SC650 Series" says nothing against the heading
            return None
        maybe = maybe - {"wet_clean"}  # "Steam Pocket Mop"
    return None if maybe - {typ} else (typ, heading)


def _too_long(line):
    import copycheck
    return len(line) > _LONGEST or len(line.split()) > copycheck.QUOTE_FAIL


def problems(field, claim, doc, data, lines, rows, source_type):
    """Reasons this list does not prove the claim. Empty when it does. `rows` is dom_lint.index_document(data)[0]."""
    import dom_lint
    n = list_loc(claim.get("loc"))
    if doc.get("kind") != "model" or field not in FIELDS or n is None:
        return ["a support list can only back a model number or a type, with the loc `list line N`"]
    heading = category(lines, rows) if source_type == "oem_web" and data[:4] != b"%PDF" else None
    if not heading:
        return ["the source is not a whole support list for one kind of machine"]
    if n not in card_lines(lines) or not codes(lines[n - 1]):
        return ["the line does not hold a card's model numbers"]
    if any(dom_lint.context_violation(set(rows[k - 1][1]) - {"h3"}, allow_own=False) for k in (n - 2, n)):
        return ["the card is not in the visible body of the page"]
    if claim.get("quote") != lines[n - 1]:
        return ["the card's number line does not match the stored quote"]
    if _too_long(lines[n - 1]):
        return ["the card's number line is too long to quote"]
    number = str((doc.get("model_number") or {}).get("v"))
    if number.casefold() not in {c.casefold() for c in codes(lines[n - 1])}:
        return ["the card does not list this model number"]
    if field == "model_number":
        return []
    got = card_type(lines[n - 3], heading)
    if not got:
        return ["the card's product name does not settle the type"]
    if got[0] != doc.get("type"):
        return [f"the list proves the type {got[0]}, the page has {doc.get('type')}"]
    if str(claim.get("v")).casefold() != got[1].casefold():
        return [f"the list's word for the type is {got[1]}"]
    return []


def find(number, lists):
    """(source, line number, quote, type, word) for the first card that lists this number and settles its type.

    `lists` is {source key: (lines, rows)}.
    """
    for source, (lines, rows) in sorted(lists.items()):
        heading = category(lines, rows)
        for n in card_lines(lines) if heading else ():
            line = lines[n - 1]
            if not _too_long(line) and number.casefold() in {c.casefold() for c in codes(line) or ()}:
                if got := card_type(lines[n - 3], heading):
                    return source, n, line, *got
    return None


def cite(text, found, retrieved):
    """The page's text with its number and type cited to the card. `unknown` becomes the type that the list proves."""
    import yaml
    doc = yaml.safe_load(text)
    source, n, quote, typ, word = found
    for key, value in (("model_number", str(doc["model_number"]["v"])), ("type_basis", word)):
        claim = {"v": value, "src": source, "loc": f"list line {n}", "quote": quote, "conf": "high", "retrieved": retrieved}
        block = yaml.safe_dump({key: claim}, sort_keys=False, allow_unicode=True, width=10 ** 6)
        text, count = re.subn(rf"(?m)^{key}:\n(?:[ ].*\n)+", lambda _m: block, text, count=1)
        if not count:
            text = re.sub(r"(?m)^type: .*\n", lambda m: m[0] + block, text, count=1)
    return re.sub(r"(?m)^type: unknown$", f"type: {typ}", text, count=1)


def main(argv=None):
    import yaml
    import box_list
    import dom_lint
    import sources
    import verify_quotes as quotes
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="cite the lists on the pages")
    parser.add_argument("ids", nargs="+", metavar="MODEL_ID")
    args = parser.parse_args(argv)
    registry = sources.load_sources(include_auto=True)
    paths = {f[:-5]: os.path.join(folder, f) for folder, _dirs, files in os.walk(os.path.join(sources.ROOT, "data", "models")) for f in files}
    lists = {}
    for ident in args.ids:
        if ident not in paths:
            parser.error(f"no model page {ident}")
        with open(paths[ident], encoding="utf-8") as stream:
            text = stream.read()
        doc = yaml.safe_load(text)
        brand = doc["brand"]
        if brand not in lists:
            saved = {k: quotes.evidence_bytes(q.get("sha256"), {}) for k, q in registry.items() if is_list(k, brand)}
            lists[brand] = {k: (quotes.extract_lines(b), dom_lint.index_document(b)[0]) for k, b in saved.items() if b}
        found = find(str(doc["model_number"]["v"]), lists[brand])
        if not found or doc.get("type") not in (found[3], "unknown"):
            print(ident, "not proved" if not found else f"the list says {found[3]}, the page says {doc.get('type')}", sep="\t")
            continue
        print(ident, found[3], found[0], f"list line {found[1]}", sep="\t")
        if args.write:
            new = box_list.insert(cite(text, found, str(registry[found[0]].get("retrieved"))), found[0], {})
            with open(paths[ident], "w", encoding="utf-8") as stream:
                stream.write(new)
    return 0


if __name__ == "__main__":
    sys.exit(main())
