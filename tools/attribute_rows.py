"""One complete label/value row of a Dirt Devil product's Specs panel.

The plain text extractor joins several dozen rows into one long line. Require every row in the
actual panel to match every cell on that line, in order. Keep normal extraction and numbering.
The store record must map this product URL to this vacuum and its title and article must agree
with the model line and the heading. Do not interpret bare "Reach" as the vacuum's operating radius.
"""
from html.parser import HTMLParser
import re

import dom_lint
import spec_rows


_LOC = re.compile(r"line (\d+), attribute row, model line (\d+), store record (\d+)")
_MODEL = re.compile(r"(?i)\b(?:[a-z]{2,6}-?\d{3,}|(?:BD|SD|UD|FD|WD|DD|M)[ -]?\d+)\w*\b")
_EXCLUSION = re.compile(r"(?i)\b(?:not|except|compar(?:e|ison)|exclud(?:e[ds]?|ing)|other than|only for|"
                        r"(?:for )?(?:the )?(?:charger|charging (?:dock|stand|base)|battery|accessory|attachment|tool|box|package) only)\b")
_COMPONENT = re.compile(r"(?i)\b(?:replacement|charg(?:er|ing (?:dock|base|stand))|battery pack|"
                        r"(?:box|package|tool|accessory|battery)(?: specs| specifications)?$)")
_IDENTITY = re.compile(r"(?i)\b(?:models?|sku|product (?:name|code|number|id)|item (?:name|code|number|id))\b")
_LABELS = {"specs.cleaning_width_in": "Cleaning Path", "specs.cord_length_ft": "Cord Length",
           "specs.dust_cup_capacity": "Dirt Cup Capacity", "specs.motor_current_a": "Motor Amps",
           "specs.hose_length_ft": "Hose Length", "specs.weight_lb": "Product Weight",
           "specs.runtime_min": "Battery Run Time", "specs.charge_time_h": "Charge Time",
           "specs.voltage_v": "Battery Volts"}


def location(loc):
    return _LOC.fullmatch(str(loc or ""))


class _Panel(HTMLParser):
    """Read only plain label and value spans inside the one main attributes list."""
    def __init__(self):
        super().__init__()
        self.panels, self.stack, self.cells, self.bad = 0, [], [], False
        self.start = 0

    def handle_starttag(self, tag, attrs):
        cls = (dict(attrs).get("class") or "").strip()
        if tag == "div" and cls == "product-main-attributes":
            self.panels += 1
            self.stack.append((tag, cls))
        elif self.stack:
            level = len(self.stack)
            expected = {1: ("ul", ""), 2: ("li", "attribute"), 3: ("span", "attr-wrap"),
                        4: ("span", "value" if len(self.cells) % 2 else "label")}
            if (tag, cls) != expected.get(level):
                self.bad = True
            if cls == "attr-wrap":
                self.start = len(self.cells)
            self.stack.append((tag, cls))
        else:
            return
        if any(k != "class" for k, _ in attrs):
            self.bad = True

    def handle_endtag(self, tag):
        if self.stack:
            opening, cls = self.stack.pop()
            if opening != tag or (cls == "attr-wrap" and len(self.cells) - self.start != 2):
                self.bad = True

    def handle_data(self, text):
        if self.stack and text.strip():
            if len(self.stack) != 5 or self.stack[-1][1] != ("value" if len(self.cells) % 2 else "label"):
                self.bad = True
            self.cells.append(" ".join(text.split()))

    def pairs(self):
        if self.bad or self.stack or self.panels != 1 or len(self.cells) % 2:
            return []
        return list(zip(self.cells[::2], self.cells[1::2]))


def problem(field, claim, doc, data, lines, source, listed):
    """Return the reason for a hold, or None for a complete, unambiguous attribute row."""
    label = _LABELS.get(field)
    loc = location(claim.get("loc"))
    if (not label or not loc or doc.get("brand") != "dirtdevil" or doc.get("kind") != "model"
            or doc.get("type") not in {"upright", "stick", "handheld", "canister"} or source.get("source_type") not in spec_rows.SOURCES
            or not re.fullmatch(r"https://dirtdevil\.com/products/[a-z0-9-]+", str(source.get("url")))):
        return "expected a vacuum attribute on its own Dirt Devil product page"
    n, m, record = map(int, loc.groups())
    code = str((doc.get("model_number") or {}).get("v"))
    rows = dom_lint.index_document(data)[0]
    if (len(lines) != len(rows) or not 1 <= m < m + 2 < n <= min(len(lines), m + 100)
            or lines[m - 1] != "Model #:" + code or lines[m] != listed.get(record) or rows[m][1] != {"h1"}
            or lines[n - 2] != "Specs" or rows[n - 2][1] != {"h2"} or rows[m - 1][1] or rows[n - 1][1]):
        return "the model, catalogue title and visible Specs block do not belong together"
    # The product template marks its Tools Included subheading as an h1 too.
    # Earlier highlights can have their own tool headings. Check the last section before Specs.
    heading = next((text for text, flags in reversed(rows[m + 1:n - 2])
                    if flags.intersection({"h1", "h2", "h3", "h4", "h5", "h6"}) and "hidden" not in flags), "")
    if (any(hit[0].casefold() != code.casefold() for hit in _MODEL.finditer(lines[m]))
            or _EXCLUSION.search(lines[m]) or _COMPONENT.search(lines[m].casefold().partition(" with ")[0])
            or (heading != lines[m] and _COMPONENT.search(heading))
            or sum(line.startswith("Model #:") for line in lines) != 1 or lines.count("Specs") != 1
            or any(("h1" in flags and text != "Tools Included")
                   or _MODEL.search(text) or _EXCLUSION.search(text)
                   for text, flags in rows[m + 1:n - 2])):
        return "another product or exclusion between the heading and the attributes"
    panel = _Panel()
    panel.feed(data.decode("utf-8", "replace"))
    panel.close()
    pairs = panel.pairs()
    if [f"{k} {v}" for k, v in pairs] != re.split(r"\s{2,}", lines[n - 1].strip()):
        return "the main attributes and extracted rows disagree"
    if (_MODEL.search(lines[n - 1]) or _EXCLUSION.search(lines[n - 1])
            or any(_IDENTITY.search(k) for k, _ in pairs)):
        return "another identity or exclusion appears inside the attributes"
    values = [v for k, v in pairs if k.casefold().rstrip(":") == label.casefold()]
    if len(values) != 1 or (label, values[0]) not in pairs or claim.get("quote") != label + " " + values[0]:
        return "expected one entire printed attribute row"
    if not re.fullmatch(r"(?:\d+(?:\.\d+)?|\.\d+) *[A-Za-z]+", values[0]):
        return "expected a bare number and unit in the attribute"
    reading = spec_rows.read_row(field[6:], doc["type"], label, values[0])
    if not reading or reading != (str(claim.get("v")), claim.get("unit")):
        return "the printed value or unit differs"
    return None
