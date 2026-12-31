#!/usr/bin/env python3
"""Specs in the product data a maker's own product page carries (LG's saved pages).

lg.com draws its spec list in the browser. The saved page has no spec lines to quote, but it holds the data they
are drawn from: one product with its stock number and groups of rows, each a term and a description.

  SPECIFICATIONS      Charging time            3.5Hr
  DIMENSIONS/WEIGHTS  Net Weight (w/o accys)   5.95 lbs

A spec, or a replacement filter's number, can use one row. Its loc is `product data, GROUP: TERM` and its quote is the
whole description. It passes only when
  - the source is the maker's own product page and holds data for exactly one product, whose stock number is this page's
    model number,
  - no title on the page names another model,
  - that group prints that term once,
  - the row reads as the recorded value and unit, and
  - the claim has a note when the description says more than the figure ("Up to 120 minutes*. *... using two batteries").
verify_quotes.py calls `problems` for every claim with such a loc.

  EVIDENCE_DIR=... python3 tools/product_data.py MODEL_ID...           # print what the saved data offers
  EVIDENCE_DIR=... python3 tools/product_data.py --write MODEL_ID...   # recite failing specs from it, add missing ones
"""
import argparse
import functools
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec_rows

SOURCES = {"oem_web", "mfr_product_page_auto"}
_LOC = re.compile(r"product data, [^:]+: .+\Z")
_SCRIPT = re.compile(r'<script[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_SCOPE = re.compile(r"(?i) \((?:w/o accys|iec)\)\Z")
_PART = re.compile(r"consumables\[\d+\]\.part_number\Z")
_CODE = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*\Z")
_MINUTES = re.compile(r"(?i)(?<![\d.])(\d+) ?min(?:ute)?s?\b")


def row_loc(loc):
    return bool(_LOC.match(str(loc or "")))


@functools.lru_cache(maxsize=4)  # one page has many claims
def product(data):
    """(stock number, {loc: [descriptions]}) of the one product a saved page holds, or None."""
    if not data or data[:4] == b"%PDF":
        return None
    found = _SCRIPT.findall(data.decode("utf-8", "replace"))
    if len(found) != 1:
        return None
    try:
        held = json.loads(found[0])["props"]["pageProps"]["productData"]
        rows = {}
        for group in held["allInfo"]:
            for row in group["tableData"]:
                if isinstance(row["description"], str) and row["description"]:
                    rows.setdefault(f"product data, {group['subtitle']}: {row['term']}", []).append(row["description"])
        return str(held["product"]["sku"]), rows
    except (KeyError, TypeError, ValueError):
        return None


def read(field, typ, loc, text):
    """((value, unit), the figure is all the row says) for this field, or None."""
    term = loc.split(": ", 1)[1]
    got = spec_rows.read_row(field, typ, _SCOPE.sub("", term), text)
    if got:
        return got, True
    if field == "battery" and term == "Battery":
        return (text, None), True
    if field == "motor_current_a" and term == "Amps" and re.fullmatch(r"\d+(?:\.\d+)?", text):
        return (text, "A"), True
    if field == "runtime_min" and term == "Battery Life" and len(_MINUTES.findall(text)) == 1:
        return (_MINUTES.search(text)[1], "min"), False
    if field == "dimensions" and term.startswith("Product ("):  # a robot's dock has its own "Home Station" row
        got = spec_rows.read_row(field, None, term, text)
        return (got, True) if got else None
    if field not in spec_rows.TEXT_FIELDS:
        words = text.split(" ")
        for n in (1, 2):  # "33.8 oz (when compressed)", "65dB Normal / 70dB Turbo"
            got = len(words) > n and spec_rows.read_row(field, typ, _SCOPE.sub("", term), " ".join(words[:n]))
            if got:
                return got, False
    return None


def problems(field, claim, doc, data, own, others, patterns, source, source_type):
    """Reasons the product data does not prove this claim. Empty when it does."""
    import verify_quotes as quotes
    if source_type not in SOURCES or not str(source).startswith(str(doc.get("brand")) + "-"):
        return ["product data needs the maker's own product page"]
    held = product(data)
    if not held:
        return ["the page holds no product data"]
    sku, rows = held
    if sku.casefold() != str((doc.get("model_number") or {}).get("v")).casefold():
        return ["the product data is for another model"]
    for title in quotes.maker_titles(data):
        if not quotes.codes_present(title, own) and quotes._other_model_in(title, own, others, patterns):
            return ["the page title names another model"]
    loc = str(claim.get("loc"))
    texts = rows.get(loc) or []
    if len(texts) != 1:
        return ["no such product data row" if not texts else "the product data prints that term more than once"]
    if claim.get("quote") != texts[0]:
        return ["the quote is not the whole product data description"]
    if _PART.match(field):
        good = loc.endswith(": Replacement Filter") and claim.get("v") == texts[0] and _CODE.match(texts[0])
        return [] if good else ["the product data row is not this part's number"]
    if not re.fullmatch(r"specs\.\w+", field):
        return ["product data can only support a spec or a replacement filter's number"]
    name = field.split(".")[1]
    got = read(name, doc.get("type"), loc, texts[0])
    if not got:
        return [f"the product data row does not print {name}"]
    (value, unit), plain = got
    if spec_rows._value(claim.get("v"), name) != spec_rows._value(value, name) or claim.get("unit") != unit:
        return [f"the product data row prints {value} {unit}, the claim records {claim.get('v')} {claim.get('unit')}"]
    return [] if plain or claim.get("note") else ["the product data row puts a condition on this figure; say so in a note"]


def find(typ, rows):
    """{field: (loc, text, (value, unit), plain)} for the fields the rows give exactly one reading of."""
    out = {}
    for field in list(spec_rows.FIELDS) + list(spec_rows.TEXT_FIELDS):
        got = [(loc, texts[0], *hit) for loc, texts in rows.items() if len(texts) == 1 and (hit := read(field, typ, loc, texts[0]))]
        if len({hit[2] for hit in got}) == 1:
            out[field] = got[0]
    return out


def main():
    import yaml
    import sources
    import verify_quotes as quotes
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    registry, cache = sources.load_sources(include_auto=True), {}
    for ident in args.ids:
        path = glob.glob(f"data/models/*/{ident}.yaml")[0]
        text = open(path, encoding="utf-8").read()
        doc = yaml.safe_load(text)
        source = (doc.get("model_number") or {}).get("src")
        held = product(quotes.evidence_bytes((registry.get(source) or {}).get("sha256") or "0", cache))
        if not held or held[0].casefold() != str(doc["model_number"]["v"]).casefold():
            print(ident, "no product data for this model")
            continue
        rows, specs, notes = held[1], dict(doc.get("specs") or {}), []
        for name, claim in specs.items():
            hits = [(loc, texts[0], hit[1]) for loc, texts in rows.items() if len(texts) == 1 and (hit := read(name, doc["type"], loc, texts[0]))
                    and spec_rows._value(hit[0][0], name) == spec_rows._value(claim.get("v"), name) and hit[0][1] == claim.get("unit")]
            if claim.get("src") != source or not hits:
                notes.append(f"{name} not in the data")
                continue
            specs[name] = {**claim, "loc": hits[-1][0], "quote": hits[-1][1]}  # a page that prints it twice has it in SUMMARY first
            if not hits[-1][2] and not claim.get("note"):
                notes.append(f"{name} needs a note: {hits[-1][1]}")
        for name, (loc, quote, (value, unit), plain) in find(doc["type"], rows).items():
            if name not in specs and plain:
                extra = {"method": "data_layer", "retrieved": str(registry[source].get("retrieved"))} if doc.get("tier") == "B" else {}
                specs[name] = {"v": value, **({"unit": unit} if unit else {}), "src": source, "loc": loc, "quote": quote, "conf": "high", **extra}
                notes.append(f"added {name} {value} {unit or ''}".strip())
        print(ident, "; ".join(notes) or "ok")
        if args.write:
            block = yaml.safe_dump({"specs": specs}, sort_keys=False, allow_unicode=True, width=10**9)
            new, count = re.subn(r"(?m)^specs:.*\n(?:  .*\n)*", lambda _: block, text, count=1)
            assert count == 1 and yaml.safe_load(new) == {**doc, "specs": specs}, path
            open(path, "w", encoding="utf-8").write(new)


if __name__ == "__main__":
    main()
