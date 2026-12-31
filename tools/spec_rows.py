#!/usr/bin/env python3
"""Labelled specification rows on the maker's own product page.

A maker prints the model number once, then lists "Weight 9.65 lbs" on lines that do not repeat it.
Such a row is evidence for the page's model when the list it sits in belongs to that model:

  line N, model line K               row on one line: "Weight : 7.89 lbs"
  lines L and N, model line K        label on line L, value on the next line N

The stored quote is line N, or lines L and N joined by a space. Line K says which model the page is for: the exact model code alone,
or after a label such as Item, Model, SKU or ID, or the page's only h1 when it holds the code and names no other model.
Battery, dimensions and filter rows hold words; the claim is the whole printed value. verify_quotes.py calls `problems` for every spec claim with such a loc.

Some shops print the model name only in the page title, far above the spec list, or print a sales name there and no
number at all. The maker's own saved store list then says which model the page is for:

  line N, heading line H, store record ID
  lines L and N, heading line H, store record ID
  line N, heading line H, page title
  lines L and N, heading line H, page title

Record ID must give this page's exact address and sell this model alone, and its title must be printed on the page.
`page title` needs no record: a title of the page is exactly this model ("Henry Eco HVR160") and none names another. H is
the "Specifications" heading the row stands under. Nothing between H and the row may name another model or start a
comparison, and the page may not print a second value for the field. The list may sit in a tab when its heading does too.

The same two forms can prove the part number of a brush roll, belt, bag or filter, from rows such as "Belt U 66120" and
"Filter HF-5 Washable 61840, DCF-3 68903". The number has to end its entry and the page's other rows with that label
have to print the same.

  EVIDENCE_DIR=... python3 tools/spec_rows.py MODEL_ID...           # print the rows that pass
  EVIDENCE_DIR=... python3 tools/spec_rows.py --write MODEL_ID...   # add the ones the page lacks
  EVIDENCE_DIR=... python3 tools/spec_rows.py --parts [--write] MODEL_ID...   # the same for part numbers

Existing specs are never changed. A field is left out when two rows, two captures, or the table and
the product text disagree.
"""
import argparse
import itertools
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dom_lint

MAX_LINES = 150  # iRobot prints the item number about 105 lines above its spec list
SOURCES = {"oem_web", "mfr_product_page_auto"}
WET = {"carpet_cleaner", "wet_clean", "spot_cleaner", "steam_mop", "extractor"}
_LOC = re.compile(r"(?:line (\d+)|lines (\d+) and (\d+)), model line (\d+)\Z")
_ADDRESS = re.compile(r"(?:line (\d+)|lines (\d+) and (\d+)), heading line (\d+), (?:store record (\d+)|page title)\Z")
PART_FIELD = re.compile(r"(consumables|parts)\[(\d+)\]\.part_number\Z")
_NUMBER_ROW = re.compile(r"(?i)\s*(brush ?roll|belt|bag|filter)s?\s*:?\s+(\S.*)")
_PART_ENTRY = re.compile(r"((?:[A-Za-z&][\w&/-]*\s+){0,4})((?=[A-Z0-9-]*\d{4})[A-Z0-9][A-Z0-9-]*)")
_PART_KIND = {"brushroll": ("parts", "brush_roll"), "belt": ("consumables", "belt"), "bag": ("consumables", "bag"), "filter": ("consumables", "filter")}
MAX_LIST = 60  # lines from the heading of a spec list to its last row
_VERSUS = re.compile(r"(?i)\b(?:vs|versus|compar(?:e|ed|ison))\b")
_IDENTITY = re.compile(r"(?i)\b(?:id|item|model|sku|product|part|order|no|number|name|code|bestellnummer|artikelnummer)\b|[#:.\s®™-]")
_SIMILAR = re.compile(r"(?i)^\W*similar models\b")
_NUM = r"(\d+(?:\.\d+)?|\.\d+|\d+,\d{1,2})"  # 5,6 is how much of Europe prints 5.6
_FT, _IN, _LB = r"(?:ft\.?|feet|foot|['’′])", r"(?:in\.?|inch(?:es)?|[\"”″])", r"(?:lbs?\.?|pounds?)"
_LITRE, _GAL = r"(?:l|ℓ|liters?|litres?)", r"(?:gal\.?|gallons?)"
_VOLUME = {"L": _LITRE, "ml": r"ml", "gal": _GAL, "oz": r"(?:fl\.? ?)?(?:oz\.?|ounces?)"}
_MIN, _HOUR = r"(?:mins?\.?|minutes)", r"(?:h|hrs?\.?|hours?)"
_WEIGHT = r"(?:product |item |net |unit |robot |robot vacuum |vacuum body |machine |cleaner only |set )?weight(?: without accessories| \(w/o accys\)| incl\. battery)?|gewicht ohne zubehör"
# field: (label without its unit, {recorded unit: printed unit})
FIELDS = {
    "weight_lb": (_WEIGHT, {"lb": _LB}),
    "weight_kg": (_WEIGHT + r"|gew\. betriebsbereit gemessen", {"kg": r"kg"}),
    "cord_length_ft": (r"(?:power )?cord length|power cord|length of cord|cable length|power cable|anschlusskabel|kabellänge", {"ft": _FT, "m": r"m"}),
    "hose_length_ft": (r"hose length", {"ft": _FT}),
    "cleaning_width_in": (r"cleaning (?:path )?width|cleaning path", {"in": _IN}),
    "motor_current_a": (r"power rating|(?:motor )?amps|amperage", {"A": r"(?:a|amps?)"}),
    "voltage_v": (r"power rating|(?:battery )?voltage|battery volts|(?:akku)?spannung", {"V": r"(?:v|volts?)"}),
    "motor_power_w": (r"power rating|wattage|(?:motor )?watts|rated (?:input )?power|nennleistungsaufnahme", {"W": r"(?:w|watts?)"}),
    "airflow_ls": (r"air ?flow|luftmenge", {"l/s": r"l/s"}),
    "airflow_cfm": (r"air ?flow", {"CFM": r"cfm"}),
    "sound_dba": (r"sound pressure level|(?:lowest )?noise(?: level)?|schalldruckpegel", {"dB(A)": r"db ?(?:\(a\)|a)", "dB": r"db"}),
    "suction_pa": (r"(?:max(?:imum)? )?suction(?: power)?|maximaler saugdruck|vacuum level ?\(max\)", {"Pa": r"pa"}),
    "runtime_min": (r"(?:max(?:imum)? |battery )?run(?:ning)? ?time|battery life|laufzeit", {"min": _MIN}),
    "charge_time_h": (r"(?:re)?charge time|(?:battery )?charging time|aufladezeit", {"h": _HOUR, "min": _MIN}),
    "clean_tank_capacity": (r"(?:clean|water|clean water) tank capacity|clean water (?:capacity|tank)|fresh water container capacity", _VOLUME),
    "water_tank_capacity": (r"water tank capacity|wassertankvolumen robot", _VOLUME),  # the tank on board a mopping robot
    "dirty_tank_capacity": (r"dirty (?:water )?tank capacity|(?:dirty|used) water (?:capacity|tank)|dirty water container capacity", _VOLUME),
    "dust_cup_capacity": (r"(?:dust|dirt) (?:cup|bin|tank) capacity|dust(?:bin)? capacity|container capacity|behältergröße|staubbehältervolumen robot|inhalt staubbehälter|dirty tank capacity", _VOLUME),
    "tank_capacity_gal": (r"(?:dirty )?tank (?:capacity|size)|container capacity|behältergröße", {"gal": _GAL, "L": _LITRE}),
}
# Rows whose value is words or several numbers. The claim must equal the whole printed value.
_SIDE = r"\d+(?:\.\d+)?\s*(?:mm|cm|in(?:ch(?:es)?)?\.?|[\"”″])?\s*(?:[lwhd]|\([lwhd]\)|\(\d+(?:\.\d+)?\s*(?:mm|cm)\))?"  # 13.78in(350mm)
_CELL = r"lithium|li|ions?|lon|polymer|ni-?mh|ni-?cd|nickel|metal|hydride|cadmium|lead|acid|lfp|ncm|nmc|lifepo4|rechargeable|removable|built|in|integrated|battery|pack|cells?|mah|ah|wh|v|volts?|max\*?"
TEXT_FIELDS = {
    "battery": (r"battery(?: type| capacity)?", rf"(?=.*(?:lith|li-?ion|ni-?mh|ni-?cd|lead.acid|mah))(?:{_CELL}|[\s\d.,x×*/()+-])+"),
    "dimensions": (r"(?:(?:(?:robot vacuum|robot|product|unit|machine) )?dimensions?(?: \([lwh][lwh x×]*\))?|robot \([wdhl][wdhl x×]*\)|abmessungen(?: des gerätes)? \([lbht][lbht x×]*\))", rf"{_SIDE}\s*[x×*]\s*{_SIDE}\s*[x×*]\s*{_SIDE}(?:\s*\(.*\))?"),
    "filtration": (r"filter(?: type)?|filtration", r".*\w.*"),
}
# The same fact in the product text, "a 4.5-foot hose". A table that rounds it to 4' is not used.
_PROSE = {
    "hose_length_ft": rf"{_NUM}[\s-]*{_FT}[\s-]*(?:long |extended |flexible |stretch )*hose",
    "cord_length_ft": rf"{_NUM}[\s-]*{_FT}[\s-]*(?:long |extended |power |retractable )*cord",
    "weight_lb": rf"(?:weigh(?:s|ing)|at) (?:only |just |under |about )*{_NUM}[\s-]*{_LB}",
    "motor_current_a": rf"{_NUM}[\s-]*amps?\b",
}
_ALSO = r"(?:\s*\(\s*[\d.,]+\s*(?:kg|g|lbs?\.?|oz|cm|mm|m|in|ft|l|ml|gal)\s*\))?"  # "9.9 lbs (4.5kg)"
_BRACKETS = str.maketrans("（）：", "():")  # ECOVACS sets its labels in full width: "Battery capacity（mAh）"
_DEEBOT = re.compile(r"(?i)deebot dimensions? ?\(wide/depth/height (mm)\)")  # the robot; the dock's row is "station dimension"
# A unit printed in the label, "Hose Length (ft): 4", counts when the value is a bare number.
_LABEL_UNIT = re.compile(r"\s*\(([^()]+(?:\([^()]*\))?)\)$")


_RUN_ON = re.compile("(?i)((?:" + "|".join(names for names, _ in (*FIELDS.values(), TEXT_FIELDS["battery"], TEXT_FIELDS["dimensions"])) + r")(?: \([^()]*(?:\([^()]*\))?\))?)(?: |(?=\d))(\S.*)")


# "Electrical Ratings: 120V 60Hz 11.6 Amps" gives two values. "Cord Length 30 Ft   Weight 13 Lbs" is two rows on one line.
_ELECTRICAL_V = re.compile(r"(?i)\W*electrical ratings?\s*:\s*(\d+ ?v)(?:olts?)?\W*")  # a cordless machine: "Electrical Ratings: 20V"
_AMPS = re.compile(r"(?i)\W*(?:maximum )?(\d+(?:\.\d+)? amps) of power\W*")  # Eureka's feature list: "12 amps of power"
_MINUTES = re.compile(r"(?i)\W*(?:max(?:imum)? |up to )?(\d+ ?min(?:ute)?s?)(?: of)?(?: long)? run ?time\W*")  # "35min Long Runtime"
_ELECTRICAL = re.compile(r"(?i)\W*electrical ratings?\s*:?\s*(\d+ ?v(?:olts?)?)[ ,/]+[56]0 ?hz[ ,/]+(\d+(?:\.\d+)? ?a(?:mps?)?)\W*")
_PRODUCT_NAME = re.compile(r"(?i:\W*product name)(?:\b|(?=[A-Z0-9]))")  # also "Product NameDreame L40s Ultra"
_TECH_HEADING = re.compile(r"(?i)\W*(?:technical (?:data|specifications?)|(?:product |tech )?spec(?:ification)?s?|technische daten)\W*")


def row_loc(loc):
    """(label line, value line, model line), 1-based, or None when loc is not a row location."""
    m = _LOC.match(str(loc or ""))
    if not m:
        return None
    value = int(m[1] or m[3])
    return int(m[2] or value), value, int(m[4])


def address_loc(loc):
    """(label line, value line, heading line, store record or 0 for the page title), or None when loc is not a row tied to the page by its address."""
    m = _ADDRESS.match(str(loc or ""))
    if not m:
        return None
    value = int(m[1] or m[3])
    return int(m[2] or value), value, int(m[4]), int(m[5] or 0)


def _tank_fits(field, typ, label):
    """Makers print "Dirty Tank Capacity" for a washer's waste water, a dry vacuum's cup and a shop vac's drum."""
    if field == "tank_capacity_gal":
        return typ == "wet_dry"
    if field == "dirty_tank_capacity":
        return typ in WET
    if field == "water_tank_capacity":
        return typ in {"robot", "steam_mop"}
    if field == "clean_tank_capacity":  # a robot's plain "Water Tank" is the one on board, a "Clean Tank" may be the dock's
        return typ != "robot" or "clean" in label
    if field == "dust_cup_capacity":
        return typ != "wet_dry" and not ("dust" not in label and typ in WET | {"floor_scrubber"})
    return True


def read_row(field, typ, label, value):
    """(number text, unit) for one printed row, or None when the label or value is not this field's. Text rows have no unit."""
    label = label.translate(_BRACKETS)
    if field in TEXT_FIELDS:
        names, printed = TEXT_FIELDS[field]
        label, value = " ".join(label.split()).strip(" :"), " ".join(value.split())
        if field == "dimensions" and typ == "robot" and _DEEBOT.fullmatch(label):
            return (value, "mm") if re.fullmatch(r"\d+(?:\.\d+)?(?:\*\d+(?:\.\d+)?){2}", value) else None
        if field == "battery" and re.fullmatch(r"(?i)battery capacity ?\(mah\)", label) and re.fullmatch(r"\d{4,5}", value):
            return value, "mAh"
        if field == "dimensions" and typ == "robot" and "robot" not in label.lower() and "des gerätes" not in label.lower():
            return None  # may be the dock. Bosch prints "Abmessungen des Gerätes" and, apart from it, "Abmessungen der Station"
        plain = label if re.search(names + r"\Z", label, re.I) else _LABEL_UNIT.sub("", label)
        named = re.fullmatch(names, plain, re.I) or (field == "dimensions" and re.fullmatch(r"product \([wlhd x×]+\)", label, re.I))
        if not named or not re.fullmatch(printed, value, re.I):
            return None
        if field == "dimensions" and not re.search(rf"\d\s*(?:mm|cm|{_IN})", value, re.I):  # "Dimensions (in): 3.4 x 13.3 x 13.3"
            in_label = _LABEL_UNIT.search(label)
            unit = in_label and next((u for u, how in (("in", _IN), ("cm", r"cm"), ("mm", r"mm")) if re.fullmatch(how, in_label[1], re.I)), None)
            return (value, unit) if unit else None
        return value, None
    if field not in FIELDS or not _tank_fits(field, typ, label.lower()):
        return None
    label, value = " ".join(label.split()).strip(" :"), " ".join(value.split())
    label = re.sub(r"(?i)\s*\(max\.?\)$", "", label)  # "Laufzeit (max)"
    # Some drum-vac tables append the unit to a cell which already carries it.
    # Keep the full printed row as evidence. Never strip a conflicting unit.
    if typ == "wet_dry":
        if field == "motor_power_w" and label.casefold() == "wattage":
            value = re.sub(r"(?i)^(\d+W) Watts$", r"\1", value)
        if field == "tank_capacity_gal" and label.casefold() == "dirt tank capacity" and re.fullmatch(r"\d+L L", value):
            return value[:-3], "L"
    names, units = FIELDS[field]
    in_label = _LABEL_UNIT.search(label)
    if in_label:
        units = {unit: printed for unit, printed in units.items() if re.fullmatch(printed, in_label[1], re.I)}
        label = label[:in_label.start()]
    if not re.fullmatch(names, label, re.I):
        return None
    if field == "runtime_min":
        value = re.sub(r"(?i)^up to ", "", value)  # every maker's run time is its longest
    if field == "charge_time_h":
        value = re.sub(r"(?i)^(?:approx(?:\.|imately)?|about|≤) ?", "", value)  # and its charge time is a round figure
        value = re.sub(r"^0?(\d+):00(?= h$)", r"\1", value)  # "05:00 h"
    if field in ("weight_lb", "weight_kg"):
        value = re.sub(r"(?i)^(?:robot|wet dry vacuum cleaner) ?[:：]? ?(?=\d)", "", value)  # "Net Weight: Robot 4.96kg": the machine, not its dock
    for unit, printed in units.items():
        if field == "suction_pa":  # printed 13,000Pa: here the comma marks thousands
            value = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", value)
        m = re.fullmatch(rf"{_NUM}\s*{printed}{_ALSO}", value, re.I) or (in_label and re.fullmatch(_NUM, value))
        if m:
            return m[1].replace(",", "."), unit
    return None


def parts(lines, first, last):
    """Label and value text of a row on one line or on two consecutive lines."""
    if first == last:
        label, colon, value = lines[last - 1].partition(":")
        cells = re.split(r"\s{2,}", lines[last - 1].strip())  # a table row: "Weight (kg)     14.2"
        if colon or len(cells) == 2:
            return (label, value) if colon else tuple(cells)
        if len(cells) == 3 and re.search(r"(?i)\bdimensions$", cells[0]) and re.search(r"(?i)\([^()]*retracted[^()]*\)$", cells[1]) and re.search(r"(?i)\([^()]*lifted[^()]*\)$", cells[2]):
            return cells[0], f"{cells[1]} {cells[2]}"  # one robot, measured with its sensor down and up
        run_on = _RUN_ON.fullmatch(lines[last - 1].strip())  # "Robot Vacuum Weight 9.9 lbs": the value must fit its field in full
        return (run_on[1], run_on[2]) if run_on else (None, None)
    return lines[first - 1], lines[last - 1]


def _once(text):
    """"Robot Vacuum Weight  Robot Vacuum Weight" is one cell that the page sets twice, for wide and narrow screens."""
    twice = re.fullmatch(r"(\S.*?)\s{2,}\1", text.strip())
    return twice[1] if twice else text


def readings(lines, first, last):
    """Every (label, value) the row can be read as. Usually one."""
    if first != last and _once(lines[first - 1]) != lines[first - 1] and _once(lines[last - 1]) != lines[last - 1]:
        return [(_once(lines[first - 1]), _once(lines[last - 1]))]
    if first == last:
        motor = re.fullmatch(r"(\d+(?:\.\d+)?)-Amp Motor: Delivers powerful cleaning performance\.", lines[last - 1])
        if motor:
            return [("Motor Amps", motor[1] + " A")]
        rated = _ELECTRICAL.fullmatch(lines[last - 1])
        if rated:
            return [("Voltage", rated[1]), ("Amps", rated[2])]
        for pattern, label in ((_ELECTRICAL_V, "Voltage"), (_AMPS, "Amps"), (_MINUTES, "Runtime")):
            if pattern.fullmatch(lines[last - 1]):
                return [(label, pattern.fullmatch(lines[last - 1])[1])]
        cells = [_RUN_ON.fullmatch(cell) for cell in re.split(r"\s{2,}", lines[last - 1].strip())]
        if len(cells) > 1 and all(cells):
            return [(cell[1], cell[2]) for cell in cells]
    label, value = parts(lines, first, last)
    return [(label, value)] if label and value.strip() else []


def _under_tech_heading(lines, rows, n):
    """True when hidden row n belongs to a collapsed table whose visible heading reads "Technical data" or the like."""
    if "spec_table" not in rows[n - 1][1]:
        return False
    above = next((k for k in range(n - 1, 0, -1) if "hidden" not in rows[k - 1][1]), 0)
    return bool(above and any(re.fullmatch(r"h\d", flag) for flag in rows[above - 1][1]) and _TECH_HEADING.fullmatch(lines[above - 1])
                and all("spec_table" in rows[k - 1][1] for k in range(above + 1, n)))


def _show_more(lines, rows, model, n):
    """True when hidden row n is the tail of the visible spec list that starts at "Product Name D20 Air Plus".

    Dreame shows the first rows and keeps the rest behind a "Learn More" button. Nothing but list rows may
    stand between the two lines: no heading, no text of another kind, and no visible line after the first hidden one."""
    if not _PRODUCT_NAME.match(lines[model - 1]) and not (model > 1 and re.fullmatch(r"(?i)\W*product name\W*", lines[model - 2])):
        return False
    shown = ["hidden" not in rows[k - 1][1] for k in range(model + 1, n + 1)]
    return (n > model and shown[0] and shown == sorted(shown, reverse=True)
            and all(rows[k - 1][1] <= {"hidden", "spec_table"} and len(lines[k - 1]) <= 160 for k in range(model + 1, n + 1)))


def quoted(lines, first, last):
    """The row as a reader sees it. A value alone, such as 8', would not say what it measures."""
    return lines[last - 1] if first == last else f"{lines[first - 1].strip()} {lines[last - 1].strip()}"


def identity_line(line, own_codes, above=""):
    """True when the line is only this page's model code, with or without a label, or is the value printed
    under the bare label "Model" and holds the code: "Model" / "Eureka WhirlWind NEN110A"."""
    import verify_quotes as quotes
    if re.fullmatch(r"(?i)\W*model(?: (?:no|number|name))?\W*", above) and len(line.split()) <= 6 and not re.search(r"[,;/&|]| and ", line):
        return quotes.codes_present(line, own_codes)
    rest = line
    for code in sorted(own_codes, key=len, reverse=True):
        rest = re.sub(r"(?i)(?<![a-z0-9])" + re.escape(str(code)) + r"(?![a-z0-9])", " ", rest)
    return rest != line and quotes.codes_present(line, own_codes) and not re.search(r"\w", _IDENTITY.sub(" ", rest))


_MOTOR = re.compile(r"\bSVX2\b")  # the motor in many Shop-Vac machines; see reports/not-vacuums.csv
_PART_ROW = re.compile(r"(?i)\W*replacement (?:filter|bag|belt|battery|brush|pad|charger)s?\W*")


# "a washable filter (HLVCF10)" prints the filter's number. A code that some page of this wiki uses as its model stays.
_PART_NUMBER = re.compile(r"(?i)(\b(?:filter|pad|bag|belt)\b[^()]{0,90})\((?:replacement (?:filter|pad|bag|belt):? )?([a-z0-9-]*\d[a-z0-9-]*)\)")


# "Assembled Unit Height45.25 In" is a height, not a model called Height45.25. The unit must follow.
_GLUED_SIZE = re.compile(r"(?i)\b(capacity|height|width|depth|length|weight)(?=\d+(?:\.\d+)? ?(?:in|inch(?:es)?|ft|feet|lbs?|kg|oz|ounces?|gal|gallons?|ml|l|liters?|litres?|mm|cm)\b)")


def _names_other(lines, n, own, others, patterns):
    """True when line n names a machine other than this page's. A part number under "Replacement Filter:" is not a machine."""
    import verify_quotes as quotes
    text = lines[n - 1]
    if n > 1 and _PART_ROW.fullmatch(lines[n - 2]) and len(text.split()) == 1:
        return False
    text = _MOTOR.sub(" ", text)
    text = _PART_NUMBER.sub(lambda m: m[0] if m[2].casefold() in {str(code).casefold() for code in others} else m[1], text)
    glued = _RUN_ON.fullmatch(text.strip())
    if glued:  # "Clean Water Capacity1.0 Gallons" holds no model called Capacity1.0
        text = f"{glued[1]} {glued[2]}"
    return quotes._other_model_in(_GLUED_SIZE.sub(r"\1 ", text), own, others, patterns)


def _another_between(lines, n, own, others, patterns):
    """_names_other for a line between a model line and its row, where the maker may shorten this page's own name.

    "The R30D is a dual-motor vacuum" under the number line R30D.8 is this machine. So is "the H60 Hub Series"
    on the H60 Hub Ultra page. R30D.6, or H60 Hub without "Series", is still another machine.
    """
    mine = [str(code) for code in own]
    short = {code.rsplit(".", 1)[0] for code in mine if re.fullmatch(r"[A-Za-z]+\d+[A-Za-z]*\.[A-Za-z0-9]+", code)}
    others = [code for code in others if str(code) not in short]
    text = lines[n - 1]
    for code in others:
        if any(own_code.casefold().startswith(str(code).casefold() + " ") for own_code in mine):
            text = re.sub(rf"(?i)(?<![\w-]){re.escape(str(code))} series\b", " ", text)
    return _names_other([*lines[:n - 1], text], n, own, others, patterns)


def crumb(lines, rows, n, own):
    """True when line n is the end of Kärcher's page path: the h1's product name and the order number without its dots.

    "WD 4 S V-20/5/22 16282600" above the h1 "Wet and dry vacuum cleaner WD 4 S V-20/5/22" is the page of 1.628-260.0."""
    name, _, number = lines[n - 1].strip().rpartition(" ")
    tops = [" ".join(text.split()) for text, flags in rows if "h1" in flags]
    path = [k for k, (_text, flags) in enumerate(rows, 1) if "breadcrumb" in flags]
    return (rows[n - 1][1] == {"breadcrumb"} and path[-1] == n and len(tops) == 1 and bool(name)
            and (tops[0] == name or tops[0].endswith(" " + name))
            and number in {re.sub(r"\D", "", str(code)) for code in own if re.fullmatch(r"\d\.\d{3}-\d{3}\.\d", str(code))})


def names_page(lines, rows, n, own, others, patterns):
    """True when line n says which model the page is for: a model number line, or the page's only h1."""
    import verify_quotes as quotes
    if crumb(lines, rows, n, own):
        return True
    if identity_line(lines[n - 1], own, lines[n - 2] if n > 1 else ""):
        return True
    if n > 1 and re.fullmatch(r"(?i)\W*product name\W*", _once(lines[n - 2])) and len(_once(lines[n - 1]).split()) <= 8:  # the name under that label
        return quotes.codes_present(lines[n - 1], own) and not _names_other(lines, n, own, others, patterns)
    if _PRODUCT_NAME.match(lines[n - 1]) and len(lines[n - 1].split()) <= 12:  # "Product Name H12 Dual Wet and Dry Vacuum"
        return quotes.codes_present(lines[n - 1], own) and not _names_other(lines, n, own, others, patterns)
    if rows[n - 1][1] & {"h2", "h3"} and len(lines[n - 1].split()) <= 8:  # "Roborock Q10 S5" above the features, under the h1 "Roborock Q10 S5 Robot Vacuum"
        text, top = " ".join(lines[n - 1].split()).casefold(), [" ".join(s.split()).casefold() for s, flags in rows if "h1" in flags]
        return (len(top) == 1 and re.match(re.escape(text) + r"(?![\w+])", top[0]) is not None and any(text.endswith(" " + str(code).casefold()) for code in own)
                and not _names_other(lines, n, own, others, patterns))
    return ("h1" in rows[n - 1][1] and sum("h1" in flags for _text, flags in rows) == 1 and quotes.codes_present(lines[n - 1], own)
            and not quotes._TITLE_PARTS.search(lines[n - 1]) and not _names_other(lines, n, own, others, patterns))


def _titles_name_other(data, own, others, patterns, exact=None):
    """True when a title of the page names another model and not this one. `exact` is the title that is this model exactly."""
    import verify_quotes as quotes
    # BISSELL titles the page of 4275F "CrossWave HydroScrub 4275": the same machine, whose last letter is the store's.
    series = {code for code in others if any(re.fullmatch(re.escape(str(code)) + r"[A-Za-z]", str(mine)) for mine in own)}
    # Bosch sets its h1 as color, model and star rating with nothing between them: "Unlimited 7 WeißBSS711W4.7 (967)".
    glued = "|".join(sorted((re.escape(str(code)) for code in own), key=len, reverse=True))
    titles = [re.sub(rf"(?<=[a-zß+])({glued})(?=\d\.\d \(\d+\))", r" \1 ", title) if glued else title
              for title in (_MOTOR.sub(" ", title) for title in quotes.maker_titles(data)) if not exact or not quotes.nickname(title, exact, own)]
    return any(not quotes.codes_present(title, own) and quotes._other_model_in(title, own, [c for c in others if c not in series], patterns)
               for title in titles)


def _claim_problems(name, claim, typ, lines, first, last):
    """(what the row reads as, reasons it is not the recorded value)."""
    got = next(filter(None, (read_row(name, typ, label, value) for label, value in readings(lines, first, last))), None)
    if not got:
        return None, [f"spec row label or value does not print {name}"]
    if _value(claim.get("v"), name) != _value(got[0], name) or claim.get("unit") != got[1]:
        return got, [f"spec row prints {got[0]} {got[1]}, the claim records {claim.get('v')} {claim.get('unit')}"]
    return got, []


def title_page(doc, data):
    """{0: title} when a title of this page is exactly the wiki page's model, for the loc `..., page title`."""
    import verify_quotes as quotes
    code = (doc.get("model_number") or {}).get("v")
    exact = [title for title in quotes.maker_titles(data) if quotes.names_exactly(title, code, doc.get("brand"))] if code and quotes._code_token(code) else []
    return {0: exact[0]} if exact else {}


def store_page(doc, source, registry, read):
    """{record id: title} for the store records that give `source`'s address and sell this page's model alone.

    `read` returns the saved bytes of a source key, or None. Only store lists the wiki page itself cites are used."""
    import store_records
    out, page = {}, _address((registry.get(source) or {}).get("url"))
    for key in doc.get("sources") or []:
        entry = registry.get(key) or {}
        if key == source or entry.get("source_type") not in SOURCES or not str(key).startswith(str(doc.get("brand")) + "-"):
            continue
        shop, data = _address(entry.get("url")).split("/")[0], read(key)
        for ident, handle in (store_records.handles(data) if data and shop else {}).items():
            title, stock, _description = store_records.records(data)[ident]
            if page == f"{shop}/products/{handle}" and (store_records.is_machine(title, doc) or store_records.own_stock(title, stock, doc)):
                out[ident] = title
    return out


def _address(url):
    """"https://us.roborock.com/products/q7-l5?variant=1" as "us.roborock.com/products/q7-l5", also for a Wayback capture."""
    url = re.sub(r"^https?://web\.archive\.org/web/\d+[a-z_]*/", "", str(url or ""))
    return re.sub(r"^https?://(?:www\.)?", "", url).split("?")[0].split("#")[0].rstrip("/").casefold()


def part_row(line):
    """[(list on the page, kind, name, number)] for "Filter HF-5 Washable 61840, DCF-3 68903", [] for any other line."""
    m = _NUMBER_ROW.fullmatch(line)
    out = []
    for entry in re.split(r"\s*,\s*", m[2].strip()) if m else []:
        got = _PART_ENTRY.fullmatch(entry)
        if not got:
            return []  # "Filter HEPA, 1200 hours"
        label = re.sub(" ", "", m[1].casefold())
        words = " ".join(got[1].split())
        noun = {"brushroll": "Brush roll"}.get(label, label.capitalize())
        name = noun if not words else f"{noun}, style {words}" if label in ("belt", "bag") else words if words.casefold().endswith(label) else f"{words} {noun.lower()}"
        out.append((*_PART_KIND[label], " ".join(w if any(c.isdigit() for c in w) or w.isupper() else w.lower() if k else w for k, w in enumerate(name.split())), got[2]))
    return out


def _part_problems(field, kind, claim, lines, first, last):
    """Reasons this row does not print the claim's part number for this kind of part."""
    group = PART_FIELD.match(field)[1]
    here = part_row(lines[last - 1]) if first == last else []
    if str(claim.get("v")) not in {number for g, k, _name, number in here if (g, k) == (group, kind)}:
        return ["spec row does not print this part number for this kind of part"]
    same = [part_row(line) for line in lines]
    return ["the page prints other part numbers in a row with this label"] if any(row and row[0][:2] == here[0][:2] and row != here for row in same) else []


def _only_heading(lines, rows, head, last):
    """True when "Specifications" is plain text on the page, as on Dreame's, and still opens the list: it is the only
    such line outside menus, the row is at most 40 lines below it, and no running text lies between."""
    alone = [n for n, line in enumerate(lines, 1) if _TECH_HEADING.fullmatch(line) and not {"nav", "breadcrumb", "hidden"} & set(rows[n - 1][1])]
    return alone == [head] and not rows[head - 1][1] and last - head <= 40 and all(len(line) <= 120 for line in lines[head:last])


def address_problems(field, claim, typ, data, lines, rows, own, others, patterns, source_type, listed):
    """The same as `problems` for a row tied to the page by its address. `listed` is store_page() for this source.
    For a part number, `typ` is the kind of part instead of the machine's type."""
    import verify_quotes as quotes
    first, last, head, ident = address_loc(claim.get("loc"))
    name = field.rsplit(".", 1)[-1]
    if source_type not in SOURCES or not data or data[:4] == b"%PDF":
        return ["spec row needs the maker's own product page"]
    if ident not in listed:
        return ["the store record is not this model at this page's address" if ident else "the page title is not exactly this model"]
    if not all(1 <= n <= len(lines) for n in (first, last, head)) or first not in (last, last - 1) or not head < first:
        return ["spec row line numbers do not fit the extracted document"]
    if quoted(lines, first, last) != claim.get("quote"):
        return ["spec row does not match the stored quote"]
    if len(rows) != len(lines) or any(rows[n - 1][0] != lines[n - 1] for n in (first, last, head)):
        return ["spec row cannot be placed in the page"]
    got, bad = (None, _part_problems(field, typ, claim, lines, first, last)) if PART_FIELD.match(field) else _claim_problems(name, claim, typ, lines, first, last)
    plain = lambda text: " ".join(str(text).split()).casefold()
    if plain(listed[ident]) not in {plain(text) for text in (*lines, *quotes.maker_titles(data))}:
        bad.append("the page does not print the store record's title")
    # WooCommerce heads its table of attributes "Additional information", so that heading counts when only the table follows.
    table = not ident and lines[head - 1].strip().casefold() == "additional information" and all("spec_table" in rows[n - 1][1] for n in range(head + 1, last + 1))
    tagged = any(re.fullmatch(r"h[2-6]", flag) for flag in rows[head - 1][1]) or not ident and _only_heading(lines, rows, head, last)
    if not tagged or not table and not _TECH_HEADING.fullmatch(lines[head - 1]):
        bad.append("spec row heading line is not a specifications heading")
    if last - head > MAX_LIST:
        bad.append(f"spec row is more than {MAX_LIST} lines from its heading")
    tab = {"faq"} & set(rows[head - 1][1]) if any(re.fullmatch(r"h[2-6]", flag) for flag in rows[head - 1][1]) else set()  # the whole list is in one tab
    for n in (head, first, last):
        issue = dom_lint.context_violation({flag for flag in rows[n - 1][1] if not re.fullmatch(r"h[2-6]", flag)} - tab, allow_own=True)
        if issue:
            bad.append("spec row: " + issue)
    between = range(head + 1, last + 1)
    if any(_VERSUS.search(lines[n - 1]) for n in between):
        bad.append("a comparison starts between the heading and the spec row")
    if any(_another_between(lines, n, own, others, patterns) for n in between):
        bad.append("another model number sits between the heading and the spec row")
    if got and any(_value(other[0], name) != _value(got[0], name) and other[1] == got[1] for other in _printed(name, typ, lines, rows)):
        bad.append(f"the page prints more than one {name}")
    exact = None if ident else listed[ident]
    if _titles_name_other(data, own, others, patterns, exact):
        bad.append("the page title names another model")
    return list(dict.fromkeys(bad))


def _printed(field, typ, lines, rows):
    """Every reading of this field on the page outside menus, reviews, comparisons and other products."""
    for n in range(1, len(lines) + 1):
        if len(lines[n - 1]) > 120 or dom_lint.context_violation({f for f in rows[n - 1][1] if not re.fullmatch(r"h[2-6]|hidden", f)}, allow_own=True):
            continue
        for first in (n, n - 1):
            if first and len(lines[first - 1]) <= 120:
                yield from filter(None, (read_row(field, typ, label, value) for label, value in readings(lines, first, n)))


def problems(field, claim, typ, data, lines, rows, own, others, patterns, source_type):
    """Reasons this row does not prove the claim. Empty when it does. `rows` is dom_lint.index_document(data)[0]."""
    where = row_loc(claim.get("loc"))
    first, last, model = where
    name = field.rsplit(".", 1)[-1]
    if source_type not in SOURCES or not data or data[:4] == b"%PDF":
        return ["spec row needs the maker's own product page"]
    if not all(1 <= n <= len(lines) for n in where) or first not in (last, last - 1) or model in (first, last):
        return ["spec row line numbers do not fit the extracted document"]
    if quoted(lines, first, last) != claim.get("quote"):
        return ["spec row does not match the stored quote"]
    if len(rows) != len(lines) or any(rows[n - 1][0] != lines[n - 1] for n in where):
        return ["spec row cannot be placed in the page"]
    got, bad = _claim_problems(name, claim, typ, lines, first, last)
    if not names_page(lines, rows, model, own, others, patterns):
        bad.append("spec row model line is not this model's own number line")
    if abs(model - last) > MAX_LINES:
        bad.append(f"spec row is more than {MAX_LINES} lines from its model line")
    hidden = "hidden" in rows[last - 1][1]
    collapsed = hidden and "hidden" not in rows[model - 1][1] and model < first and (_under_tech_heading(lines, rows, first) or _show_more(lines, rows, model, last))
    for n in {first, last, model}:
        flags = set(rows[n - 1][1])
        if hidden:
            if "hidden" not in flags and not collapsed:
                bad.append("spec row in a collapsed panel needs a model line in the same panel")
            flags.discard("hidden")
        if n == model:
            flags -= {"h2", "h3"}  # names_page read the whole heading
            if crumb(lines, rows, model, own):
                flags.discard("breadcrumb")
        if got:  # some shops set the labels of a spec list as small headings; the row itself was read in full above
            flags -= {"h3", "h4", "h5", "h6"}
        issue = dom_lint.context_violation(flags, allow_own=True)
        if issue:
            bad.append("spec row: " + issue)
    if hidden and not (collapsed and _show_more(lines, rows, model, last)):
        label = lines[model - 2] if model > 1 else ""
        if not re.match(r"(?i)\W*(?:id|item|model|sku|order|bestellnummer|artikelnummer)\b", lines[model - 1]) and not re.fullmatch(r"(?i)\W*(?:id|item|model|sku)(?: (?:no|number|#))?\W*", label):
            bad.append("spec row in a collapsed panel needs a labelled model number")
    elif model > first:
        bad.append("spec row comes before its model line")
    lo, hi = sorted((model, last))
    for n in range(lo + 1, hi + 1):
        text = lines[n - 1]
        if n == model or _SIMILAR.match(text) or (n > 1 and _SIMILAR.match(lines[n - 2]) and ":" not in lines[n - 2]):
            continue
        if _another_between(lines, n, own, others, patterns):
            bad.append("another model number sits between the spec row and its model line")
            break
    if _titles_name_other(data, own, others, patterns):
        bad.append("the page title names another model")
    return list(dict.fromkeys(bad))


def _value(printed, field):
    """What two records of one field must share to be the same value."""
    if field in TEXT_FIELDS:
        return " ".join(str(printed).split()).casefold()
    try:
        return float(printed)
    except (TypeError, ValueError):
        return None


def text_disagrees(field, value, unit, lines):
    """True when the product text gives numbers for this field and none of them is `value`."""
    pattern = _PROSE.get(field) if unit != "m" else None
    said = {float(m[1]) for s in lines if 30 <= len(s) <= 600 for m in re.finditer(pattern, s, re.I)} if pattern else set()
    return bool(said) and float(value) not in said


# A robot heavier than this was weighed with its dock. A home machine heavier than 35 lb was weighed in
# its carton or as a case of several. `find` leaves such rows for a person; the quote check does not use these.
_HEAVIEST_LB, _HEAVIEST_HOME_LB = {"robot": 12}, 35


def _not_battery_rated(found):
    """Power fields that do not fit the battery voltage: they rate the charger or dock, or cannot be told apart from it."""
    volts, amps, watts = (float(found[k]["v"]) if k in found else None for k in ("voltage_v", "motor_current_a", "motor_power_w"))
    if not volts or (amps and watts and not .75 <= watts / (volts * amps) <= 1.3) or (watts and watts / volts > 30):
        return {"motor_current_a", "motor_power_w"}
    return set()


def find(page, data, own, others, patterns, source_type, listed=None):
    """{field: claim without src} for every row on this page that passes `problems` or, where no model line serves,
    `address_problems`. Conflicting rows are left out."""
    import verify_quotes as quotes
    if source_type not in SOURCES or not data or data[:4] == b"%PDF":
        return {}
    lines, (rows, _) = quotes.extract_lines(data), dom_lint.index_document(data)
    if len(rows) != len(lines):
        return {}
    models = [n for n, s in enumerate(lines, 1) if len(s) < 160 and names_page(lines, rows, n, own, others, patterns)]
    heads = [n for n, s in enumerate(lines, 1) if listed and (_TECH_HEADING.fullmatch(s) or 0 in listed and s.strip().casefold() == "additional information")]
    found, clash = {}, set()
    for n in range(1, len(lines) + 1):
        for first in (n, n - 1):
            if first < 1 or len(lines[first - 1]) > 120 or len(lines[n - 1]) > 120:
                continue
            for field, (label, value) in itertools.product((*FIELDS, *TEXT_FIELDS), readings(lines, first, n)):
                got = read_row(field, page.get("type"), label, value)
                if not got or (field == "filtration" and field not in (page.get("specs") or {})):
                    continue  # a filter row is used to re-quote a claim, not to add one
                near = [f"model line {k}" for k in sorted(models, key=lambda k: abs(k - n)) if abs(k - n) <= MAX_LINES]
                near += [f"heading line {k}, " + (f"store record {ident}" if ident else "page title") for k in reversed(heads) if 0 < n - k <= MAX_LIST for ident in listed]
                for anchor in near:
                    claim = {"v": got[0] if field in TEXT_FIELDS else format(float(got[0]), ".15g"), "unit": got[1], "quote": quoted(lines, first, n),
                             "loc": (f"line {n}" if first == n else f"lines {first} and {n}") + f", {anchor}"}
                    args = ("specs." + field, claim, page.get("type"), data, lines, rows, own, others, patterns, source_type)
                    if not (address_problems(*args, listed) if anchor.startswith("heading") else problems(*args)):
                        old = found.get(field)
                        if old and _value(old["v"], field) != _value(got[0], field):
                            clash.add(field)
                        found.setdefault(field, claim)
                        break
    battery = page.get("type") == "robot" or 0 < float(found.get("voltage_v", {}).get("v", 0)) < 60 or any(re.match(r"(?i)\W*(?:battery (?:life|run ?time|charging time)|run ?time|charge time)\b", s) for s in lines)
    if battery and float(found.get("voltage_v", {}).get("v", 0)) >= 100:
        # Ratings of the charger or dock, not of the machine.
        clash.update({"voltage_v", "motor_power_w", "motor_current_a", "cord_length_ft"})
    elif battery:
        clash.add("cord_length_ft")
        clash.update(_not_battery_rated(found))
    if page.get("type") != "robot" and any(re.search(r"(?i)\b(?:power cord|cord length)\b", s) for s in lines):
        clash.add("battery")  # Eureka's page for a corded upright prints "Battery Capacity 5200 mAh"
    size = _value(found["dimensions"]["v"], "dimensions") if "dimensions" in found else None
    if size and any(size in _value(s, "dimensions") and re.search(r"(?i)\b(?:dock|base|station|box|package)\b", s) for s in lines):
        clash.add("dimensions")  # iRobot prints the dock's size again on the robot's row
    if size and page.get("type") == "robot":  # no robot vacuum is over 6 inches tall, so this is a dock
        per_inch = 25.4 if re.search(r"\dmm|\d mm", size) else 2.54 if re.search(r"\d ?cm", size) else 1
        sides = [float(side) for side in re.findall(r"\d+(?:\.\d+)?", size)[:3]]
        if min(sides) > 6 * per_inch or max(sides) > 24 * per_inch:  # Roborock prints a Saros Z70 133.89 inches wide
            clash.add("dimensions")
    if found.get("hose_length_ft", {}).get("unit") == "ft" and float(found["hose_length_ft"]["v"]) < 3:
        clash.add("hose_length_ft")  # metres labelled as feet
    for field, per_lb in (("weight_lb", 1), ("weight_kg", .4536)):
        row = found.get(field, {"v": 0, "quote": ""})
        bare = re.search(r"(?i)without accessories|ohne zubehör", row["quote"])  # the machine alone, whatever its size
        if float(row["v"]) > per_lb * _HEAVIEST_LB.get(page.get("type"), float("inf") if bare else _HEAVIEST_HOME_LB):
            clash.add(field)
    return {k: v for k, v in found.items() if k not in clash and not text_disagrees(k, v["v"], v["unit"], lines)}


def find_page(doc, registry, catalog, read):
    """{field: claim} over every maker product page the wiki page cites. `read` returns bytes or None for a source key."""
    import verify_quotes as quotes
    own = quotes._page_codes(doc) or [code for code in quotes._codes(doc) if quotes._code_token(code)]
    others = quotes.other_brand_codes(doc, catalog)
    patterns = quotes.brand_code_patterns([code for _pid, code in catalog.get(doc["brand"], [])])
    found, clash = {}, set()
    for key in doc.get("sources") or []:
        kind = (registry.get(key) or {}).get("source_type")
        data = read(key) if kind in SOURCES else None
        for field, claim in (find(doc, data, own, others, patterns, kind, {**store_page(doc, key, registry, read), **title_page(doc, data)}) if data else {}).items():
            unit = {"unit": claim["unit"]} if claim["unit"] else {}
            old = found.setdefault(field, {"v": claim["v"], **unit, "src": key, "loc": claim["loc"],
                                           "quote": claim["quote"], "conf": "high"})
            if (_value(old["v"], field), old.get("unit")) != (_value(claim["v"], field), claim["unit"]):
                clash.add(field)
    if doc.get("tier") == "B":  # the site then says the value was extracted by a tool, not checked by hand
        for claim in found.values():
            claim.update(method="spec_table", retrieved=str(registry[claim["src"]].get("retrieved")))
    return {field: claim for field, claim in found.items() if field not in clash}


def find_parts(doc, registry, catalog, read):
    """[(list on the page, entry)] for every part row on the maker pages this wiki page cites."""
    import verify_quotes as quotes
    own = quotes._page_codes(doc) or [code for code in quotes._codes(doc) if quotes._code_token(code)]
    others = quotes.other_brand_codes(doc, catalog)
    patterns = quotes.brand_code_patterns([code for _pid, code in catalog.get(doc["brand"], [])])
    out, seen = [], set()
    for key in doc.get("sources") or []:
        source_type = (registry.get(key) or {}).get("source_type")
        data = read(key) if source_type in SOURCES else None
        listed = {**store_page(doc, key, registry, read), **title_page(doc, data)} if data and data[:4] != b"%PDF" else {}
        if not listed:
            continue
        lines, rows = quotes.extract_lines(data), dom_lint.index_document(data)[0]
        heads = [n for n, line in enumerate(lines, 1) if _TECH_HEADING.fullmatch(line)]
        extra = {"method": "spec_table", "retrieved": str(registry[key].get("retrieved"))} if doc.get("tier") == "B" else {}
        for n, line in enumerate(lines, 1):
            for (group, kind, name, number), head, ident in itertools.product(part_row(line), heads, listed):
                claim = {"v": number, "src": key, "loc": f"line {n}, heading line {head}, " + (f"store record {ident}" if ident else "page title"),
                         "quote": quoted(lines, n, n), "conf": "high", **extra}
                if number in seen or address_problems(f"{group}[0].part_number", claim, kind, data, lines, rows, own, others, patterns, source_type, listed):
                    continue
                seen.add(number)
                out.append((group, {"kind": kind, "name": name, "part_number": claim} if group == "consumables" else {"name": name, "category": kind, "part_number": claim}))
    return out


def add_specs(text, claims):
    """Page text with `claims` appended to its specs block. Every other line stays as it was."""
    import yaml
    body = "".join("  " + line + "\n" for line in
                   yaml.safe_dump(claims, sort_keys=False, allow_unicode=True, width=10**6).splitlines())
    block = re.search(r"(?m)^specs:(?: \{\})?[ ]*\n(?:(?:[ ].*)?\n)*", text)
    if block:
        kept = "specs:\n" if "{}" in block[0].splitlines()[0] else block[0]
        out = text[:block.start()] + kept + body + text[block.end():]
    else:
        out = text.rstrip("\n") + "\nspecs:\n" + body
    before, after = yaml.safe_load(text), yaml.safe_load(out)
    if after != {**before, "specs": {**(before.get("specs") or {}), **claims}}:
        raise ValueError("adding the specs would change something else on the page")
    return out


# 6 of the 54 weights we can compare on Black+Decker's US pages differ from its own data sheets, too many to use unchecked.
# Its "Product Dimensions" are often the carton: 27.8 x 18.0 x 44.4 in for a hand vacuum.
_UNRELIABLE = {("blackanddecker", "weight_lb"), ("blackanddecker", "dimensions")}


def implausible(doc, new, checked):
    """Fields in `new` that tools/plausibility.py would flag on this page, unless a person already confirmed the value."""
    import plausibility
    rows, _stale = plausibility.evaluate([{**doc, "specs": {**(doc.get("specs") or {}), **new}}],
                                         [entry for entry in checked if entry["id"] == doc["id"]])
    return {finding.field for finding, state in rows if state != "checked"} & set(new)


def main(argv=None):
    import yaml
    import plausibility
    import sources
    import verify_quotes as quotes
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="add the rows the page lacks")
    parser.add_argument("--parts", action="store_true", help="part numbers instead of specs")
    parser.add_argument("ids", nargs="+", metavar="MODEL_ID")
    args = parser.parse_args(argv)
    registry, catalog = sources.load_sources(include_auto=True), quotes.load_brand_catalog(sources.ROOT)
    paths = {name[:-5]: os.path.join(folder, name) for folder, _dirs, names
             in os.walk(os.path.join(sources.ROOT, "data", "models")) for name in names}
    checked = (yaml.safe_load(plausibility.CHECKED.read_text(encoding="utf-8")) or {}).get("checked") or []
    for ident in args.ids:
        if ident not in paths:
            parser.error(f"no model page {ident}")
        with open(paths[ident], encoding="utf-8") as stream:
            text = stream.read()
        doc = yaml.safe_load(text)
        if args.parts:
            import store_records
            parts = find_parts(doc, registry, catalog, lambda key: quotes.evidence_bytes(registry[key].get("sha256"), {}))
            new = store_records.missing(doc, parts)
            for group, e in parts:
                print(ident, group, e["name"], e["part_number"]["v"], e["part_number"]["src"], e["part_number"]["loc"], "" if (group, e) in new else "(page has one)", sep="\t")
            if args.write and new:
                text = store_records.add(text, new)  # made first: opening the file empties it
                with open(paths[ident], "w", encoding="utf-8") as stream:
                    stream.write(text)
            continue
        found = find_page(doc, registry, catalog, lambda key: quotes.evidence_bytes(registry[key].get("sha256"), {}))
        new = {field: claim for field, claim in found.items()
               if field not in (doc.get("specs") or {}) and (doc["brand"], field) not in _UNRELIABLE}
        if "weight_kg" in new and ("weight_lb" in new or "weight_lb" in (doc.get("specs") or {})):
            del new["weight_kg"]
        odd = implausible(doc, new, checked)
        new = {field: claim for field, claim in new.items() if field not in odd}
        for field, claim in found.items():
            print(ident, field, claim["v"], claim.get("unit", ""), claim["src"], claim["loc"], "" if field in new else "(already has one)" if field in (doc.get("specs") or {}) else "(left out: doubtful)", sep="\t")
        if args.write and new:
            text = add_specs(text, new)
            with open(paths[ident], "w", encoding="utf-8") as stream:
                stream.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
