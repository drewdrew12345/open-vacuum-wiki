#!/usr/bin/env python3
"""What ships with the vacuum: the "What's in the box?" list on the maker's own product page.

BISSELL prints the model number, the heading, and then one line per item with its order number:

  4329F                                              model line
  What's in the box?                                 box line
  FreshStart™ Antimicrobial Filter 1640898           the item

A claim with the loc `line N, box line B, model line K` can support an attachment, or the part number of a
consumable or part. The quote is the whole item line, and the number is the last word of it.

BISSELL folds the list away until a reader clicks the heading. The model line and the heading must be visible, and
only list items may stand between the heading and line N. verify_quotes.py calls `problems` for every such claim.

  EVIDENCE_DIR=... python3 tools/box_list.py MODEL_ID...           # print what the saved pages offer
  EVIDENCE_DIR=... python3 tools/box_list.py --write MODEL_ID...   # add what the page lacks
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SOURCES = {"oem_web", "mfr_product_page_auto"}
MAX_ITEMS = 25
FIELD = re.compile(r"(?:attachments\[\d+\]\.(?:part_number|ref)|(?:consumables|parts)\[\d+\]\.part_number)\Z")
_LOC = re.compile(r"line (\d+), box line (\d+), model line (\d+)\Z")
_HEADING = re.compile(r"(?i)what[’']s in the box\s*\??")
_ITEM = re.compile(r"(?P<name>\S.*[^\W\d_]{2}.*?)\s+#?(?P<number>(?=[A-Z0-9-]*\d{3})[A-Z0-9][A-Z0-9-]{3,})")
_ITEM_TAGS = {"hidden", "h3", "h4"}


def box_loc(loc):
    m = _LOC.fullmatch(str(loc or ""))
    return tuple(map(int, m.groups())) if m else None


def item(line):
    """("Crevice Tool", "1611504") for "Crevice Tool 1611504". None when the line prints no order number."""
    m = _ITEM.fullmatch(line.strip())
    return (m["name"], m["number"]) if m and len(line) <= 120 else None


def _bare(text):
    """A number line without its label: "Model No. 4072L" and "4072L" are both "4072l"."""
    return re.sub(r"[\W_]+", "", re.sub(r"(?i)\b(?:id|item|model|sku|product|no|number)\b", " ", text)).casefold()


def list_problem(data, lines, rows, n, box, model, own, others, patterns):
    """Why line n is not an item of this model's own box list, or None."""
    import dom_lint
    import spec_rows
    import verify_quotes
    if not 1 <= model < box < n <= len(lines) or len(rows) != len(lines):
        return "box list line numbers do not fit the extracted document"
    if not _HEADING.fullmatch(lines[box - 1].strip()) or "hidden" in rows[box - 1][1]:
        return "box line is not a visible \"What's in the box?\" heading"
    if not spec_rows.identity_line(lines[model - 1], own) or dom_lint.context_violation(set(rows[model - 1][1]), allow_own=True):
        return "box list model line is not this model's own visible number line"
    folded = "hidden" in rows[box][1]
    for k in range(box + 1, n + 1):
        flags = set(rows[k - 1][1])
        if flags - _ITEM_TAGS or ("hidden" in flags) != folded or len(lines[k - 1]) > 120 or re.search(r"[.!?]\s*$", lines[k - 1]):
            return "something other than list items stands between the box line and this line"
    if n - box > MAX_ITEMS:
        return "box list item is too far from its heading"
    foreign = {_bare(str(code)) for code in others}
    if any(len(lines[k - 1]) <= 60 and _bare(lines[k - 1]) in foreign for k in range(model + 1, box)):
        return "another model number line stands between the model line and the box list"
    for title in verify_quotes.maker_titles(data):
        if not verify_quotes.codes_present(title, own) and verify_quotes._other_model_in(title, own, others, patterns):
            return "the page title names another model"
    return None


def problems(field, claim, data, lines, rows, own, others, patterns, source, source_type, brand):
    """Reasons this item line does not prove the claim. Empty when it does. `rows` is dom_lint.index_document(data)[0]."""
    if not FIELD.match(field):
        return ["a box list can only support an attachment or the part number of a consumable or part"]
    if source_type not in SOURCES or not data or data[:4] == b"%PDF" or not str(source).startswith(f"{brand}-"):
        return ["a box list needs the maker's own product page"]
    n, box, model = box_loc(claim.get("loc"))
    why = list_problem(data, lines, rows, n, box, model, own, others, patterns)
    if why:
        return [why]
    if claim.get("quote") != lines[n - 1]:
        return ["box list item does not match the stored quote"]
    got = item(lines[n - 1])
    if not got:
        return ["box list item prints no order number"]
    if got[1].casefold() in {str(code).casefold() for code in others}:
        return ["the number of this box list item is another vacuum's model number"]
    if field.endswith("part_number") and str(claim.get("v")) != got[1]:
        return [f"box list item prints {got[1]}, the claim records {claim.get('v')}"]
    return []


def find(data, lines, rows, own, others, patterns):
    """(line, box line, model line, name, number) for every item the page's box list proves."""
    import spec_rows
    out = []
    boxes = [n for n, text in enumerate(lines, 1) if _HEADING.fullmatch(text.strip())]
    if len(boxes) != 1 or len(rows) != len(lines):
        return out
    for model in [n for n in range(1, boxes[0]) if "hidden" not in rows[n - 1][1] and spec_rows.identity_line(lines[n - 1], own)][:1]:
        for n in range(boxes[0] + 1, min(boxes[0] + MAX_ITEMS, len(lines)) + 1):
            got = item(lines[n - 1])
            if got and list_problem(data, lines, rows, n, boxes[0], model, own, others, patterns):
                break
            if got and got[1].casefold() not in {str(code).casefold() for code in others}:
                out.append((n, boxes[0], model, *got))
    return out


def entry(name, claim):
    """(section, record) for one item: filters and pads are consumables, brushes that wear are parts, the rest is an attachment."""
    if re.search(r"(?i)\bfilter\b", name):
        return "consumables", {"kind": "filter", "name": name, "part_number": claim}
    if re.search(r"(?i)\bmop pads?\b", name):
        return "consumables", {"kind": "mop_pad", "name": name, "part_number": claim}
    if re.search(r"(?i)\bbrush ?roll\b|\bedge cleaning brush\b", name):
        return "parts", {"name": name, "category": "brush_roll" if re.search(r"(?i)roll", name) else "other", "part_number": claim}
    return "attachments", {"name": name, "standard": True, "part_number": claim, "ref": {k: claim[k] for k in ("src", "loc", "quote")}}


def additions(doc, registry, catalog, read):
    """(source, {section: [records]}) from the cited or same-model page that lists the most items the page lacks."""
    import dom_lint
    import verify_quotes as quotes
    import yaml
    own = quotes._page_codes(doc) or [c for c in quotes._codes(doc) if quotes._code_token(c)]
    others = quotes.other_brand_codes(doc, catalog)
    patterns = quotes.brand_code_patterns([code for _pid, code in catalog.get(doc["brand"], [])])
    known = yaml.safe_dump([doc.get(k) for k in ("attachments", "consumables", "parts")])
    best = (None, {})
    number = re.compile(r"(?i)(?<![a-z0-9])" + re.escape(str(doc["model_number"]["v"])) + r"(?![a-z0-9])")
    for sid, entry_ in sorted(registry.items(), key=lambda kv: (kv[0] not in (doc.get("sources") or []), kv[0])):
        if not sid.startswith(doc["brand"] + "-") or entry_.get("source_type") not in SOURCES or not (
                sid in (doc.get("sources") or []) or number.search(str(entry_.get("url")).rsplit("/", 1)[-1])):
            continue
        data = read(entry_.get("sha256"))
        if not data or data[:4] == b"%PDF":
            continue
        lines, got = quotes.extract_lines(data), {}
        for n, box, model, name, num in find(data, lines, dom_lint.index_document(data)[0], own, others, patterns):
            if num in known:
                continue
            claim = {"v": num, "src": sid, "loc": f"line {n}, box line {box}, model line {model}", "quote": lines[n - 1], "conf": "high"}
            if doc.get("tier") == "B":
                claim.update(method="spec_table", retrieved=str(entry_.get("retrieved")))
            section, record = entry(name, claim)
            got.setdefault(section, []).append(record)
        if sum(map(len, got.values())) > sum(map(len, best[1].values())):
            best = (sid, got)
    return best


def insert(text, source, new):
    """The page text with the new records added and the source listed."""
    import yaml
    for section, records in new.items():
        body = yaml.safe_dump(records, sort_keys=False, allow_unicode=True, width=10 ** 6)
        text = re.sub(rf"(?m)^{section}: \[\]\n", "", text)
        at = re.search(rf"(?m)^{section}:\n", text)
        head = "" if at else f"{section}:\n"
        at = at.end() if at else re.search(r"(?m)^sources:\n", text).start()
        text = text[:at] + head + body + text[at:]
    if source not in (yaml.safe_load(text).get("sources") or []):
        at = re.search(r"(?m)^sources:\n", text).end()
        text = text[:at] + f"- {source}\n" + text[at:]
    return text


def main(argv=None):
    import glob
    import sources
    import verify_quotes as quotes
    import yaml
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("models", nargs="+")
    ap.add_argument("--write", action="store_true", help="add the items to the pages")
    args = ap.parse_args(argv)
    registry, catalog, cache = sources.load_sources(include_auto=True), quotes.load_brand_catalog("."), {}
    for mid in args.models:
        path = glob.glob(f"data/models/*/{glob.escape(mid)}.yaml")
        if not path:
            print(f"{mid}: no such page")
            continue
        text = open(path[0], encoding="utf-8").read()
        doc = yaml.safe_load(text)
        if doc.get("tier", "A") not in ("A", "B"):
            continue
        source, new = additions(doc, registry, catalog, lambda sha: quotes.evidence_bytes(sha, cache) if sha else None)
        for section, records in new.items():
            for record in records:
                print(f"{mid}\t{section}\t{record['name']}\t{record['part_number']['v']}\t{source}")
        if new and args.write:
            text = insert(text, source, new)  # made first: opening the file empties it
            with open(path[0], "w", encoding="utf-8") as out:
                out.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
