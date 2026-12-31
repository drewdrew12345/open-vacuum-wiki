"""Numbered filters and pads on archived BLACK+DECKER US vacuum pages.

A 'supply row N, model line M' links the complete Includes or Replacement Filters
row to the model at the top of the same product. No inference from a range name.
"""
from collections import Counter
import re

import dom_lint

BRAND = "blackanddecker"
_LOC = re.compile(r"supply row ([1-9]\d*), model line ([1-9]\d*)")
_FIELD = re.compile(r"consumables\[(\d+)\]\.part_number")
_ARCHIVE = re.compile(r"https://web\.archive\.org/web/\d{14}id_/https?://www\.blackanddecker\.com"
                      r"(?::80)?/products/[a-z0-9/-]+/([a-z0-9]+)/?", re.I)
_MODEL = re.compile(r"Model No\. ([A-Z0-9]+)(?:  ?(?:New|Discontinued))?")
_EXCLUSION = re.compile(r"(?i)\b(?:excluding|excludes|except|not|never|without|only|instead|incompatible)\b")
_CODE = r"(?=[A-Z]*\d)[A-Z]{1,7}\d{1,6}[A-Z]{0,3}"
# Match complete descriptions. The order number of an adjacent tool is never a filter.
_FILTERS = (
    (r"Washable Foam Filter \((E\d{4})\)", "Washable foam filter"),
    (r"Washable Filter \((HNVCF\d+)\)", "Washable filter"),
    (r"Washable pleated filter \((VLPF\d+)\) and Pre-filter", "Washable pleated filter"),
    (r"(DBSVF\d+) filter", "Filter"),
    (r"(VPF\d+) washable pleated filter", "Washable pleated filter"),
    (r"(VPF\d+) [Ww]ashable pre-filter", "Washable pre-filter"),
    (r"(VSPF\d+[A-Z]+) washable linen fresh scented pre-filter", "Linen fresh scented pre-filter"),
)
_PADS = ((r"Washable microfiber pads \(model (SMP\d+)\)", "Washable microfiber pads"),
         (r"Lift & Reach head pads? \(model (SMP\d+)\)", "Lift & Reach head pads"))


def supply_loc(loc):
    return _LOC.fullmatch(str(loc or ""))


def _items(text, typ):
    if typ == "steam_mop" and text.startswith("Steam mop "):
        for pattern, name in _PADS:
            for hit in re.finditer(r"\b[12] " + pattern + r"(?= |$)", text):
                yield "mop_pad", name, hit[1]
    elif typ in {"handheld", "upright", "stick"}:
        for item in re.split(r"\(\d+\) ", text)[1:]:
            for pattern, name in _FILTERS:
                if match := re.fullmatch(pattern, item.strip()):
                    yield "filter", name, match[1]


def supplies(doc, key, record, data):
    """Yield (row, model line, kind, label, number, quote) for one verified product section."""
    code = str((doc.get("model_number") or {}).get("v") or "")
    url = _ARCHIVE.fullmatch(str(record.get("url") or ""))
    if (doc.get("brand") != BRAND or doc.get("kind") != "model" or record.get("source_type") != "oem_web"
            or not key.startswith(BRAND + "-") or not url or url[1].upper() != code or not data):
        return
    rows, _ = dom_lint.index_document(data)
    anchors = [i for i, (text, _) in enumerate(rows) if text.startswith("Model No.")]
    headings = [i for i, (text, _) in enumerate(rows) if text == "Product Specs"]
    titles = [i for i, (_, flags) in enumerate(rows) if "h1" in flags]
    if len(anchors) != 1 or len(headings) != 1:
        return
    a, head = anchors[0], headings[0]
    match = _MODEL.fullmatch(rows[a][0])
    if (not match or match[1] != code or rows[a][1] or titles != [a + 1]
            or rows[a + 1][1] != {"h1"} or not a + 1 < head <= a + 40 or rows[head][1] != {"h2"}):
        return
    end = head + 1
    while end < len(rows) and rows[end][1] == {"spec_table"}:
        end += 1
    if end >= len(rows) or rows[end] != ("Owner's Toolbox", {"h2"}) or end - head > 30:
        return
    table = [text for text, _ in rows[head + 1:end]]
    if any(_EXCLUSION.search(t) or re.search(r"(?i)\b(?:for (?:model|use)|fits?|compatible|model no\.)\b", t)
           for t in table):
        return
    included = [t for t in table if t.startswith("Includes ")]
    replacements = [t for t in table if t.startswith("Replacement Filters ")]
    if len(included) != 1 or len(replacements) > 1:
        return
    box = included[0]
    # Some pages give a completely different machine in the box contents.
    machines = re.findall(r"(?i)\b([a-z]+[0-9][a-z0-9]+) (?:hand |stick |upright )?(?:vacuum|vac)\b", box)
    machines += re.findall(r"\b(?:HHV|HNV|HCU|BDH|HWVI|HLV|DB1|BDL)[A-Z0-9]*\d[A-Z0-9]*\b", box)
    if any(other.upper() != code and not re.fullmatch(r"(?:HHVKF|HNVCF)\d+", other) for other in machines):
        return
    typ = doc.get("type")
    for j, text in enumerate(table, head + 2):
        if len(text.split()) > 40 or len(text) > 300:
            continue
        if text in replacements and typ in {"handheld", "stick", "upright"}:
            hit = re.fullmatch(r"Replacement Filters\s{2,}(" + _CODE + ")", text)
            if hit and hit[1] != code:
                yield j, a + 1, "filter", "Replacement filter", hit[1], text
        if text == box:
            seen = Counter(re.findall(r"\b" + _CODE + r"\b", text))
            for kind, label, number in _items(text[len("Includes"):].strip(), typ):
                if seen[number] == 1:
                    yield j, a + 1, kind, label, number, text


def problem(field, claim, doc, key, record, data):
    at = _FIELD.fullmatch(field)
    if not at:
        return "a supply row only supports a consumable order number"
    entry = doc["consumables"][int(at[1])]
    for j, a, kind, label, number, text in supplies(doc, key, record, data):
        if (claim.get("loc") == f"supply row {j}, model line {a}" and claim.get("quote") == text
                and entry.get("kind") == kind and entry.get("name") == label and claim.get("v") == number):
            return None
    return "no matching order number on this model's own supply row"


def find(doc, registry, read):
    if doc.get("brand") != BRAND:
        return []
    found = {}
    for key in doc.get("sources") or []:
        record = registry.get(key) or {}
        if record.get("source_type") != "oem_web" or not _ARCHIVE.fullmatch(str(record.get("url"))):
            continue
        for j, a, kind, label, number, quote in supplies(doc, key, record, read(key)):
            note = ("BLACK+DECKER lists this code in the box contents." if quote.startswith("Includes")
                    else "BLACK+DECKER lists this code under Replacement Filters.")
            claim = dict(v=number, conf="high", src=key, loc=f"supply row {j}, model line {a}", quote=quote, note=note)
            found.setdefault(number, ("consumables", dict(kind=kind, name=label, part_number=claim)))
    return list(found.values())
