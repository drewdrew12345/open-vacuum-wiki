#!/usr/bin/env python3
"""Which iRobot machines a part fits: the part's own page on irobot.com, with its "Compatible with:" list of names.

  Filter for Roomba® Plus 405 & 505 Combo Robots, 3-Pack       the page's one main heading, line N - 2
  Replacing your filter regularly ...                          the description
  Item # 4849900 4849900                                       line N
  ...
  Compatible with:                                             the list, one machine a line
  Roomba® Plus 405 Combo Robot + AutoWash™ Dock                line M
  Roomba® Plus 505 Combo Robot + AutoWash™ Dock

A claim with the loc `line N, fit name line M` supports the part number of a consumable or part. The quote is line N.
Line M must be this page's whole name, apart from trademark signs, "iRobot", "vacuum" and, for a Combo, "& mop": the
Plus 505 is not the Plus 505X, and "+ AutoWash Dock" has to be there when the machine comes with one. The heading and
the description, which shorten the names ("405 & 505 Combo Robots"), prove nothing, and neither does a list of docks or
series. A single affirmative fit sentence may instead name both the part and an entire robot + dock between the
heading and the number. Most copies come from the Wayback Machine. verify_quotes.py calls `problems` for every such claim.

  EVIDENCE_DIR=... python3 tools/name_lists.py MODEL_ID...           # print the parts the saved pages offer
  EVIDENCE_DIR=... python3 tools/name_lists.py --write MODEL_ID...   # add the ones the page lacks
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FIELD = re.compile(r"(consumables|parts)\[(\d+)\]\.part_number\Z")
_LOC = re.compile(r"line (\d+), fit name line (\d+)\Z")
_ITEM = re.compile(r"Item # (\d{7}) \1")
_ADDRESS = re.compile(r"(?:https://web\.archive\.org/web/\d{14}(?:id_)?/)?https://www\.irobot\.com/en_US/[^?#]+/(\d{7})\.html\Z")
_FITS = re.compile(r"(?i)(?:.*[.!] )?(?:only )?compatible with:")
_MACHINE = re.compile(r"(?i)(?:irobot |braava|roomba)")
_KINDS = tuple((re.compile("(?i)" + pattern), group, kind, label) for pattern, group, kind, label in (
    (r"replenishment kit", "parts", "other", "Replenishment kit"),
    (r"edge-sweeping brush(?:es)?", "parts", "other", "Edge-sweeping side brush"),
    (r"rubber brush(?:es)?", "parts", "brush_roll", "Multi-surface rubber brush"),
    (r"multi-surface (?:bristle )?brush(?:es)?", "parts", "brush_roll", "Multi-surface bristle brush"),
    (r"roller mop", "consumables", "mop_pad", "PowerSpin roller mop"),
    (r"mop pads?", "consumables", "mop_pad", "Mop pads"),
    (r"(?:dirt disposal|debris) bags?", "consumables", "bag", "Dirt disposal bags"),
    (r"wet filter", "consumables", "filter", "Wet filter"),
    (r"carbon filter", "consumables", "filter", "Carbon filter"),
    (r"filter", "consumables", "filter", "Filter"),
    (r"battery", "parts", "battery", "Battery"),
))
_NOT_THIS = re.compile(r"(?i)\b(?:cover|door|holder|housing|bin|tank|bundle|charger|dock)\b")


def name_loc(loc):
    m = _LOC.fullmatch(str(loc or ""))
    return (int(m[1]), int(m[2])) if m else None


def what_it_is(heading):
    """"Filter for Roomba® Plus 405 & 505 Combo Robots, 3-Pack" as ("filter", "3"): the words before the machines, and the count."""
    text = re.sub(r"[®™©\u200b-\u200d\ufeff]", "", heading)
    count = re.search(r"(?i)\b(\d+)-(?:pack|pk)\b", text)
    return re.split(r"(?i) for | \| ", text)[0].strip(), count[1] if count else None


def kind(heading):
    """(list on the page, kind or category, our name) for a part's heading, or None for anything we do not file."""
    text, _count = what_it_is(heading)
    if text.casefold() == "pad washing roller":
        return ("parts", "other", "Dock pad washing roller")
    if _NOT_THIS.search(text):
        return None
    return next(((group, what, label) for pattern, group, what, label in _KINDS if pattern.search(text)), None)


def label(heading):
    name, count = kind(heading)[2], what_it_is(heading)[1]
    return name + (f", {count} per pack" if count and count != "1" else "")


def machine(name):
    """One machine's name as both the wiki and iRobot's lists print it, reduced to the words that tell machines apart."""
    text = " ".join(re.sub(r"[®™©\u200b-\u200d\ufeff]", "", str(name)).casefold().rstrip(".").split())
    text = re.sub(r"^irobot ", "", text)
    if "combo" in text:
        text = re.sub(r" vacuum (?:&|and) mop\b", "", text)
    text = re.sub(r"\brobot vacuum\b(?! (?:&|and) )", "robot", text)
    return re.sub(r"\bcleaners\Z", "cleaner", text)


def own_name(doc):
    return machine(str(doc.get("name")).replace(str((doc.get("model_number") or {}).get("v")), ""))


def fit_names(lines):
    """{line number: machine} for the page's one "Compatible with:" list, which ends at the first line that is no machine."""
    heads = [n for n, line in enumerate(lines, 1) if _FITS.fullmatch(line.strip()) and not re.match(r"(?i)\s*not\b", line)]
    out = {}
    for n in range(heads[0] + 1, len(lines) + 1) if len(heads) == 1 else ():
        if not _MACHINE.match(lines[n - 1].strip()) or len(lines[n - 1]) > 120:
            break
        out[n] = machine(lines[n - 1])
    return out


def _product_fits(lines, n):
    """The explicit list, or a complete fit sentence for a dock component in the product's own header."""
    if not 3 <= n <= len(lines):
        return {}
    heading, description = lines[n - 3:n - 1]
    listed = fit_names(lines)
    # Do not treat a dock roller as a floor roller or accept lists of docks.
    component = re.fullmatch(r"(.+?) for (AutoWash™? dock)", heading, re.I)
    if not component:
        if what_it_is(heading)[0].casefold() == "pad washing roller":
            return {}
        return listed if listed and min(listed) > n else {}
    if listed or any(re.search(r"(?i)\b(?:incompatible|compatible|except)\b", line)
                     for i, line in enumerate(lines, 1) if i != n - 1):
        return {}
    part, dock = component.groups()
    if not kind(heading) or re.search(r"(?i)\b(?:not|except|without)\b", part):
        return {}
    fit = re.fullmatch(r"The " + re.escape(part) + r" is compatible with "
                       r"(Roomba[®™]? [\w®™ -]+ robot \+ " + re.escape(dock) + r")\.?", description, re.I)
    if not fit or re.search(r"(?i)\b(?:not|except|series|family|or|and)\b", fit[1]):
        return {}
    return {n - 1: machine(fit[1])}


def page_problem(url, data, lines, rows, n):
    """Why this is not one part's page with a list of machines, or None."""
    import dom_lint
    address = _ADDRESS.match(str(url or ""))
    if not address or not data or data[:4] == b"%PDF" or len(rows) != len(lines) or not 3 <= n <= len(lines):
        return "a fit list of names needs the part's own page on irobot.com"
    item = _ITEM.fullmatch(lines[n - 1])
    if [i for i, row in enumerate(rows, 1) if "h1" in row[1]] != [n - 2] or not item or sum(1 for line in lines if _ITEM.fullmatch(line)) != 1:
        return "the page's one item number does not stand under its one main heading"
    if item[1] != address[1]:
        return "the page's address and its item number line give different parts"
    if not kind(lines[n - 3]):
        return "the heading does not name a part we file"
    names = _product_fits(lines, n)
    if not names:
        return "the page has no single list of compatible machines"
    if n - 1 in names and dom_lint.context_violation(set(rows[n - 3][1]), allow_own=True):
        return "the part heading is outside the visible product body"
    if any(dom_lint.context_violation(set(rows[k - 1][1]), allow_own=False) for k in (n, *names)):
        return "the item number or the fit list is not in the visible body of the page"
    return None


def problems(field, claim, doc, data, lines, rows, others, url, source_type):
    """Reasons this part page does not prove the claim. Empty when it does. `rows` is dom_lint.index_document(data)[0]."""
    at = FIELD.match(field)
    if not at:
        return ["a fit list of names can only support the part number of a consumable or part"]
    if source_type != "oem_web" or doc.get("brand") != "irobot":
        return ["a fit list of names needs the maker's own page for the part"]
    n, m = name_loc(claim.get("loc"))
    why = page_problem(url, data, lines, rows, n)
    if why:
        return [why]
    if claim.get("quote") != lines[n - 1] or str(claim.get("v")) != _ITEM.fullmatch(lines[n - 1])[1]:
        return ["the item number line does not match the claim"]
    if _product_fits(lines, n).get(m) != own_name(doc):
        return ["the fit list does not print this machine's name on that line"]
    if str(claim.get("v")) in {str(code) for code in others}:
        return ["the part number is another machine's number"]
    entry = (doc.get(at[1]) or [])[int(at[2])]
    if (at[1], entry.get("kind") or entry.get("category")) != kind(lines[n - 3])[:2]:
        return ["the entry is filed as another kind of part than the page's heading names"]
    return []


def find(doc, pages, others):
    """[(list, entry)] for the parts whose saved pages name this machine. `pages` is {source key: (url, data, lines, rows, n)}."""
    out, mine = [], own_name(doc)
    for key, (_url, _data, lines, _rows, n) in sorted(pages.items()):
        m = next((m for m, name in _product_fits(lines, n).items() if name == mine), None)
        v = _ITEM.fullmatch(lines[n - 1])[1]
        if not m or v in {str(code) for code in others} or v in {e["part_number"]["v"] for _g, e in out}:
            continue
        group, what, _name = kind(lines[n - 3])
        claim = {"v": v, "src": key, "loc": f"line {n}, fit name line {m}", "quote": lines[n - 1], "conf": "high",
                 "note": "iRobot's page for this part names this robot under \"Compatible with\"."}
        if m == n - 1:
            claim["note"] = "iRobot names the robot and its dock together in the fit sentence above the item number."
        name = label(lines[n - 3])
        out.append((group, {"kind": what, "name": name, "part_number": claim} if group == "consumables" else {"name": name, "category": what, "part_number": claim}))
    return out


def load_pages(registry, read):
    """{source key: (url, data, lines, rows, item number line)} for every saved part page that can prove a fit."""
    import dom_lint
    import verify_quotes as quotes
    out = {}
    for key, entry in registry.items():
        if not key.startswith("irobot-part-") or entry.get("source_type") != "oem_web" or not (data := read(key)):
            continue
        lines, rows = quotes.extract_lines(data), dom_lint.index_document(data)[0]
        n = next((i for i, line in enumerate(lines, 1) if _ITEM.fullmatch(line)), 0)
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
        path = os.path.join(sources.ROOT, "data", "models", "irobot", ident + ".yaml")
        if not os.path.exists(path):
            parser.error(f"no iRobot model page {ident}")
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
