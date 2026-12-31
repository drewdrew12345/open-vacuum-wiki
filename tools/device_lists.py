#!/usr/bin/env python3
"""Which machines a Kärcher accessory fits: the accessory's own page, with its list of compatible devices.

  Flachfaltenfilter KFI 4410            the page's one main heading
  Bestellnummer: 2.863-005.0            line N
  ...
  Kompatible Geräte                     a heading
  WD 4 Car Kit                          the names of the machines, one per line
  WD 4 P S V-20/5/22

Several machines share a name, so the names alone settle nothing. The page's own data gives each one's order number:

  "compatible_devices":[{"part_number":"13481140","name":"WD 4 Car Kit"}, ...]

A claim with the loc `line N, device list 1.348-114.0` supports the part number of a consumable or part. The quote is
line N. The list must hold this page's exact order number under this page's own name, and the page must print that name
under the heading. "cross_selling", the maker's suggestions, proves nothing. verify_quotes.py calls `problems` for every
such claim.

  EVIDENCE_DIR=... python3 tools/device_lists.py MODEL_ID...           # print the parts the saved pages offer
  EVIDENCE_DIR=... python3 tools/device_lists.py --write MODEL_ID...   # add the ones the page lacks
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FIELD = re.compile(r"(consumables|parts)\[(\d+)\]\.part_number\Z")
_LOC = re.compile(r"line (\d+), device list (\d\.\d{3}-\d{3}\.\d)\Z")
_ORDER = re.compile(r"(?:Artikelnummer|Bestellnummer|Order number|Part number|Bestelnummer): (\d\.\d{3}-\d{3}\.\d)")
_HEADING = re.compile(r"(?i)kompatible geräte|compatible (?:devices|machines|appliances|products)|(?:compatibele|geschikte) (?:apparaten|machines)")
_ADDRESS = re.compile(r"https://www\.karcher\.com/[^?#]*-p(\d{8})\Z")
_PUSH = re.compile(r"self\.__next_f\.push\((\[.*?\])\)</script>", re.S)
# (what the heading says, list on the page, kind or category, our name for it). The first that matches counts.
_KINDS = tuple((re.compile("(?i)" + pattern), group, kind, label) for pattern, group, kind, label in (
    (r"^filter set for vc 4s and vc 4s premium$", "consumables", "filter", "Filter set"),
    (r"^filterzakken voor robotstation \(\d+ x [\d,]+ l\)$", "consumables", "bag", "Robot station filter bags"),
    (r'^wv \d+ (?:narrow )?suction lip \([\d.]+\"\)$', "consumables", "squeegee_blade", "Window squeegee blade"),
    (r"^filter hepa 1[234] VC \d+i$", "consumables", "filter", "HEPA filter"),
    (r"^filterpatrone hepa$", "consumables", "filter", "HEPA cartridge filter"),
    (r"^hepa flat pleated filter$", "consumables", "filter", "HEPA flat pleated filter"),
    (r"^microfibre pad$", "consumables", "scrub_pad", "Microfibre pad"),
    (r"^set hepa T 11/1$", "consumables", "filter", "HEPA retrofit set"),
    (r"^set suction lip$", "consumables", "squeegee_blade", "Squeegee blade set"),
    (r"^filter$", "consumables", "filter", "Filter"),
    (r"^rvm \d+ mop set$", "consumables", "mop_pad", "Mop set"),
    (r"^entschichtungswalze, braun, \d+ mm$", "consumables", "scrub_pad", "Brown stripping roller pad"),
    (r"^filter, exhaust$", "consumables", "filter", "Exhaust filter"),
    (r"^(?:filter, motor protection|motor protective filter)$", "consumables", "filter", "Motor protection filter"),
    (r"^wischtuch set rcv 2, rvc 3 \(2 st\.\)$", "consumables", "mop_pad", "Mopping cloths"),
    (r"^wv levelling blades? \(\d+ ?mm\) \(wv ?\d+(?:/(?:wv)?\d+)+\)$", "consumables", "squeegee_blade", "Window squeegee blades"),
    (r"vliesfilter(?:beutel|tüten?)", "consumables", "bag", "Fleece filter bags"),
    (r"papierfilter(?:beutel|tüten?)", "consumables", "bag", "Paper filter bags"),
    (r"stofffilterbeutel", "consumables", "bag", "Cloth filter bag"),
    (r"sicherheitsfiltersack", "consumables", "bag", "Safety filter bags"),
    (r"flee?ce filter bags?|filter bags? fleece", "consumables", "bag", "Fleece filter bags"),
    (r"paper filter bags?", "consumables", "bag", "Paper filter bags"),
    (r"filter bags? renovation|renovation filter bags?", "consumables", "bag", "Renovation filter bags"),
    (r"filter bags?", "consumables", "bag", "Filter bags"),
    (r"flachfaltenfilter ultimate", "consumables", "filter", "Ultimate flat pleated filter"),
    (r"flachfaltenfilter|flat.pleated filter", "consumables", "filter", "Flat pleated filter"),
    (r"(?:patronen|kartuschen)filter|cartridge filter", "consumables", "filter", "Cartridge filter"),
    (r"motorschutzfilter|motor protection filter", "consumables", "filter", "Motor protection filter"),
    (r"membranfilter|membrane filter", "consumables", "filter", "Membrane filter"),
    (r"hepa.?1[234].?filter", "consumables", "filter", "HEPA filter"),
    (r"hepa.?filter", "consumables", "filter", "HEPA filter"),
    (r"replacement filter", "consumables", "filter", "Replacement filter"),
    (r"walzenbürste|bürstenwalze|roller brush", "parts", "brush_roll", "Roller brush"),
    (r"^beyond walze (?:KFL \d+, )?FCV \d+(?:, FCV \d+)*$", "parts", "brush_roll", "Beyond roller"),
    (r"^teppichwalze (?:KFL \d+, )?FCV \d+(?:, FCV \d+)*$", "parts", "brush_roll", "Carpet roller"),
    (r"steinwalzen?(?:set)?", "parts", "brush_roll", "Roller for stone floors"),
    (r"pet & home walze", "parts", "brush_roll", "Pet & Home roller"),
    (r"multi-surface fc rollers", "parts", "brush_roll", "Multi-surface rollers"),
    (r"scheibenb(?:ü|ue)rste|disc brush", "parts", "other", "Disc brush"),
    (r"roller pad", "consumables", "scrub_pad", "Roller pad"),
    (r"diamond pad", "consumables", "scrub_pad", "Diamond pad"),
    (r"(?:red|green|black|white|brown|beige|yellow|blue)? ?pads?(?=,|\Z)", "consumables", "scrub_pad", "Pad"),
    (r"rubber lip|squeegee blade|sauglippe", "consumables", "squeegee_blade", "Squeegee blades"),
))
# Whole headings only. In particular a nozzle kit is one item with one number,
# and a hose extension, a hand tool and an adapter are not replacement hoses.
_TOOLS = tuple((re.compile(pattern, re.I), category, label) for pattern, category, label in (
    (r"abs plug-in connect module", "electrical", "Plug-in Connect module"),
    (r"add-on kit revolving signal light B100/B", "electrical", "Revolving signal light kit"),
    (r"window vac extension kit", "wand", "Window vacuum extension kit"),
    (r"replacement wall charger for (?:WV|KB|VC|FC|EDI) \d\w*(?:,? (?:and )?(?:(?:WVP?|KB|VC|FC|EDI) ?\d\w*|premium|cordless))*", "electrical", "Replacement wall charger"),
    (r"verlängerungssaugrohr", "wand", "Extension tube"),
    (r"sprüh-/saugschlauch puzzi, länge \d+ m", "hose", "Puzzi spray and suction hose"),
    (r"\d+(?:,\d+)? m saugschlauchverlängerung", "hose", "Suction hose extension"),
    (r"oil resistant vacuum hose, DN \d+, \d+ ?ft", "hose", "Oil-resistant vacuum hose"),
    (r"electrically conductive (?:suction hose|vacuum hose, DN \d+, \d+ ?ft)", "hose", "Conductive vacuum hose"),
    (r"vacuum hose, DN \d+, \d+ ?ft", "hose", "Vacuum hose"),
    (r"saugschlauch, NT, DN \d+, länge [\d,]+ m, clip 2\.0, bajonett 2\.0", "hose", "Clip 2.0 and bayonet 2.0 suction hose"),
    (r"umschaltbare nass- und trockensaugdüse mit integrierter parknase", "floor_tool", "Switchable wet and dry floor nozzle"),
    (r"hartflächenadapter für bodendüse \d+ mm", "attachment", "Hard-floor adapter for floor nozzle"),
    (r"polsterdüse zum einstecken in sprüh-/saugpistole für puzzi", "upholstery_tool", "Upholstery tool for Puzzi spray gun"),
    (r"teppichbodenreinigungs-set mit bodendüse \d+ mm für puzzi", "attachment", "Puzzi carpet cleaning kit with floor nozzle"),
    (r"drilling dust nozzle|bohrstaubfänger", "attachment", "Drilling dust nozzle"),
    (r"saugpinselset", "attachment", "Dusting brush set"),
    (r"saugpinsel, DN \d+|suction brush", "attachment", "Dusting brush"),
    (r"autoinnenreinigungsset|car cleaning kit", "attachment", "Car interior cleaning kit"),
    (r"absaugset für elektrowerkzeuge", "attachment", "Power tool dust extraction kit"),
    (r"nozzle kit: crevice nozzle, upholstery nozzle, suction brush", "attachment", "Nozzle and dusting brush kit"),
    (r"fugendüse, DN \d+, kunststoff, \d+ mm|(?:vac pac )?crevice (?:tool|nozzle)", "attachment", "Crevice tool"),
    (r"autodüse|car nozzle", "attachment", "Car nozzle"),
    (r"extra lange fugendüse", "attachment", "Extra-long crevice tool"),
    (r"polsterdüse, DN \d+", "upholstery_tool", "Upholstery nozzle"),
    (r"shoe!cleaner SE \d+(?:-\d+)? compact, SE \d+(?: spot|, \d+, \d+)", "attachment", "Shoe cleaning attachment"),
    (r"power brush", "attachment", "Power brush"),
    (r"SE support handgriff", "other", "SE support handle"),
    (r"squeegee, straight", "squeegee", "Straight squeegee"),
    (r'\d+" sidewinder hard floor brush w/1\.5"', "floor_tool", "Sidewinder hard floor brush"),
    (r'\d+" sidewinder carpet tool w/1\.5" neck', "floor_tool", "Sidewinder carpet tool"),
    (r"suction nozzle narrow \(WV 1/2/3\)", "attachment", "Narrow window nozzle"),
    (r"battery power (?:18|36)/\d{2}", "battery", "Battery Power"),
    (r"starter kit battery power (?:18|36)/\d{2}", "electrical", "Battery Power starter kit"),
    (r"schnellladegerät battery power (?:18|36) V", "electrical", "Battery Power fast charger"),
    (r'\d+" double row brush', "brush_roll", "Double row brush"),
    (r"umschaltbare bodendüse, DN \d+, breite \d+ mm, mit parkhaken, geeignet für textil- und hartflächen", "floor_tool", "Switchable floor nozzle"),
    (r"floor nozzle", "floor_tool", "Floor nozzle"),
    (r"hartflächenadapter \d+ mm", "attachment", "Hard-floor adapter"),
    (r"hartflaechenaufsatz DN \d+", "attachment", "Hard-floor attachment"),
    (r"hartflächenadapter handdüse", "attachment", "Hard-surface adapter for hand nozzle"),
    (r"suction hose accessories", "attachment", "Suction hose accessory"),
    (r"nozzle complete", "attachment", "Complete nozzle"),
    (r"sprüh-/saugpistole puzzi", "attachment", "Puzzi spray and suction gun"),
    (r"sprüh-/saugrohr puzzi, länge \d+ mm", "wand", "Puzzi spray and suction tube"),
    (r"spot brush", "attachment", "Spot brush"),
    (r"homebase adapter", "attachment", "Homebase adapter"),
    (r"wv \d+ narrow suction nozzle \(white\)", "attachment", "Narrow white window nozzle"),
    (r"small suction nozzle \(\d+mm\)", "attachment", "Small suction nozzle"),
    (r"rvf \d+ universalwalze", "brush_roll", "Universal roller"),
    (r"se waschpolsterdüse", "upholstery_tool", "Upholstery extraction nozzle"),
    (r"zubehörschlauch, CV, länge \d+ m", "hose", "Accessory hose"),
    (r'\d+" extension tool', "attachment", "Extension tool"),
    (r"ersatzdüse BRS \d+/\d+ C", "attachment", "Replacement spray nozzle"),
    (r"zündschlüssel, CV, 2x", "other", "Ignition keys, pair"),
    (r"adapter sprüh-/saugschlauch BRC", "attachment", "BRC spray and suction hose adapter"),
    (r"saugrohr, CV, DN \d+, länge \d+ mm, kunststoff, schwarz, geeignet für: CV \d+", "wand", "Suction tube"),
    (r"sprüh-/saugschlauch \d+(?:,\d+)?m", "hose", "Spray and suction hose"),
    (r"saugrohr, DN \d+, länge \d+ mm, stahl verchromt, geeignet für: (?:T|NT)[\d /TN,]+", "wand", "Chrome-plated steel tube"),
    (r"metal suction tube", "wand", "Metal suction tube"),
    (r"adapter clip DN (\d+) auf konus DN \1", "attachment", "Clip to cone adapter"),
    (r"plastic bend", "attachment", "Plastic elbow"),
    (r"pad roller shaft", "pad_driver", "Roller pad shaft"),
    (r"handdüse", "upholstery_tool", "Hand nozzle for upholstery"),
    (r"flexibel vloermondstuk puzzi, breedte \d+ mm", "floor_tool", "Flexible Puzzi floor nozzle"),
    (r"set of rollers stone", "brush_roll", "Roller set for stone floors"),
    (r"set of rollers blue", "brush_roll", "Blue roller set"),
    (r"adapter clip neu auf clip alt DN \d+", "attachment", "New to old clip adapter"),
    (r"hose packaged NW\d+ \d+\.\d+m", "hose", "Vacuum hose"),
    (r"suction hose complete replacement", "hose", "Replacement suction hose"),
    (r"2-in-1 waschdüse XXL", "attachment", "XXL 2-in-1 extraction nozzle"),
    (r"nozzle kit: crevice nozzle, upholstery nozzle, suction brush, accessories holder", "attachment", "Nozzle and dusting brush kit with holder"),
    (r"elbow packaged NW\d+", "attachment", "Elbow"),
    (r"push handle", "other", "Push handle"),
    (r"set suction tube", "wand", "Suction tube set"),
    (r"microfiber cleaning cloth", "attachment", "Microfiber cleaning cloth"),
    (r"fast battery recharger 18V", "electrical", "18 V fast battery charger"),
    (r"seitenb(?:ue|ü)rste", "other", "Side brush"),
    (r"b(?:ue|ü)rste", "other", "Brush"),
    (r"haushaltsset", "attachment", "Household nozzle kit"),
    (r"splash guard for BD\d+ and BR\d+", "other", "Splash guard"),
    (r"flächendüse DN \d+ für hartflächen und teppichflächen", "floor_tool", "Hard floor and carpet nozzle"),
    (r"holder suction bar complete", "other", "Squeegee storage holder"),
    (r"mop clip", "attachment", "Mop clip"),
    (r"double hook", "attachment", "Double hook"),
    (r"add-on kit deflector roll stackable B\d+", "other", "Deflector roller kit"),
    (r"dehnsaugschlauch, CV, DN \d+, länge \d+,\d+ m, konus, bajonett 1\.0", "hose", "Stretch hose"),
    (r"se waschfugendüse", "attachment", "Crevice extraction nozzle"),
    (r"brush-head R75", "other", "R75 brush head assembly"),
    (r"schnellladegeraet battery power 18 V dual", "electrical", "Battery Power dual fast charger"),
    (r"suction bar oil resistant replacement BR", "squeegee", "Oil-resistant squeegee"),
    (r"microfibre roller", "brush_roll", "Microfibre roller"),
    (r"flexible fugendüse", "attachment", "Flexible crevice tool"),
    (r"blasadapterset", "attachment", "Blower adapter set"),
))
# A holder or cover for a filter is not a filter, and a set may hold anything.
_NOT_THIS = re.compile(r"(?i)halter|holder|deckel|cover|adapter|gehäuse|housing|dichtung|seal|rahmen|frame|reinig|clean(?:er|ing)|zubeh|accessor|motor(?!schutz| protection| protective)")
_WORDS = {"weich": "soft", "mittel": "medium", "hart": "hard", "rot": "red", "grün": "green", "schwarz": "black", "weiß": "white", "gelb": "yellow",
          "blau": "blue", "braun": "brown", "beige": "beige", "grau": "gray", "soft": "soft", "medium": "medium", "hard": "hard", "red": "red", "green": "green",
          "black": "black", "white": "white", "yellow": "yellow", "orange": "orange", "blue": "blue", "brown": "brown", "gray": "gray", "grey": "gray"}


def device_loc(loc):
    m = _LOC.fullmatch(str(loc or ""))
    return (int(m[1]), m[2]) if m else None


def digits(number):
    return re.sub(r"\D", "", str(number))


def plain(text):
    return " ".join(str(text).split()).casefold()


def _tool(heading):
    return next((("parts", category, name) for pattern, category, name in _TOOLS if pattern.fullmatch(heading)), None)


def kind(heading):
    """(list on the page, kind or category, our name) for an accessory's heading, or None for anything we do not file."""
    if re.search(r"(?i)\b(?:not|except|nicht|ausgenommen|außer|niet|behalve)\b", heading):
        return None
    if tool := _tool(heading):
        return tool
    if plain(heading) == "fabric filter bag for dry vacuum cleaners":
        return "consumables", "bag", "Fabric filter bag"
    if _NOT_THIS.search(heading):
        return None
    return next(((group, what, label) for pattern, group, what, label in _KINDS if pattern.search(heading)), None)


def label(heading):
    """Our name for the accessory: what it is, then the maker's type code, class, colour, size and count."""
    if tool := _tool(heading):
        name = tool[2]
        if "Battery Power" in name:
            return name + ", " + re.search(r"\b(?:18|36)(?:/\d+| V)\b", heading)[0]
        if re.match(r'\d+"', heading):
            return name + ", " + heading.split('"')[0] + " in"
        sizes = re.findall(r"\b(?:DN \d+|NW\d+|\d+(?:[.,]\d+)? ?(?:ft|mm|m))\b", heading)
        return name + "".join(", " + re.sub(r"(?<=\d)(?=[fm])", " ", size.replace(",", ".")) for size in dict.fromkeys(sizes))
    name = kind(heading)[2]
    code = re.search(r"\b(?:KFI \d+|R\d{2})\b", heading)
    hepa = re.search(r"(?i)hepa.?(1[234])", heading)
    if hepa:
        name = f"HEPA {hepa[1]} filter"
    if name in ("Pad", "Diamond pad", "Roller pad", "Disc brush", "Roller brush", "Multi-surface rollers"):
        words = [_WORDS[w] for w in re.findall(r"\w+", heading.casefold()) if w in _WORDS]
        if words:
            name = " ".join([*dict.fromkeys(words), name.lower()]).capitalize()
    if name == "Robot station filter bags":
        count, size = re.search(r"\((\d+) x ([\d,]+)", heading).groups()
        return f"{name}, {size.replace(',', '.')} L, {count} per pack"
    if name == "Window squeegee blade":
        return name + ", " + heading.split("(")[1].split('"')[0] + " in"
    size = re.search(r"\b(\d+) ?mm\b(?!/)", heading)
    count = re.search(r"\b(\d+) (?:Stück|Piece|St\.)", heading)
    return name + (f" {code[0]}" if code else "") + (f", {size[1]} mm" if size else "") + (f", {count[1]} per pack" if count and count[1] != "1" else "")


def product(data):
    """The accessory in the page's own data, or None when the page is not one accessory's."""
    parts = []
    for m in _PUSH.finditer(data.decode("utf-8", "replace")):
        try:
            item = json.loads(m[1])
        except ValueError:
            continue
        if len(item) == 2 and item[0] == 1 and isinstance(item[1], str):
            parts.append(item[1])
    text, found = "".join(parts), []
    for m in re.finditer(r'"product":(?=\{)', text):
        try:
            item, _end = json.JSONDecoder().raw_decode(text, m.end())
        except ValueError:
            continue
        if isinstance(item, dict) and "compatible_devices" in item and item not in found:
            found.append(item)
    return found[0] if len(found) == 1 and found[0].get("type") == "accessory" else None


def own_name(doc):
    """"Kärcher FCV 3 1.056-122.0" as "fcv 3"."""
    number = str((doc.get("model_number") or {}).get("v"))
    return plain(re.sub(r"(?i)^kärcher ", "", str(doc.get("name")).replace(number, "")))


def page_problem(url, data, lines, rows, n):
    """Why this is not one accessory's page with a list of machines, or None."""
    import dom_lint
    address = _ADDRESS.match(str(url or ""))
    if not address or not data or data[:4] == b"%PDF" or len(rows) != len(lines) or not 2 <= n <= len(lines):
        return "a device list needs the accessory's own page on karcher.com"
    order = _ORDER.fullmatch(lines[n - 1])
    if [i for i, row in enumerate(rows, 1) if "h1" in row[1]] != [n - 1] or not order:
        return "the order number does not stand right under the page's one main heading"
    if dom_lint.context_violation(set(rows[n - 2][1]), allow_own=True):
        return "the accessory heading is outside the product body"
    if dom_lint.context_violation(set(rows[n - 1][1]), allow_own=False):
        return "the order number is not in the visible body of the page"
    if not kind(lines[n - 2]):
        return "the heading does not name a part we file"
    item = product(data)
    if not item or digits(order[1]) != address[1] or item.get("part_number") not in (order[1], address[1]):
        return "the page's address, its data and its order number line do not give the same accessory"
    if plain(item.get("name")) != plain(lines[n - 2]):
        return "the product data names another accessory than the heading"
    return None


def fit_problem(data, lines, rows, number, name):
    """Why the list does not hold this machine, or None."""
    import dom_lint
    item = product(data)
    devices = item and item.get("compatible_devices")
    if not isinstance(devices, list) or not all(isinstance(d, dict) and d.get("name") for d in devices):
        return "missing compatible device list"
    if not re.fullmatch(r"\d\.\d{3}-\d{3}\.\d", number):
        return "the machine needs its whole order number"
    listed = [d for d in devices if d.get("part_number") in (number, digits(number))]
    if not listed:
        return "the device list does not hold this machine's order number"
    if {plain(d["name"]) for d in listed} != {name}:
        return "the device list gives this order number another name"
    heads = [i for i, (text, flags) in enumerate(rows) if "h2" in flags and _HEADING.fullmatch(text.strip())]
    if len(heads) != 1 or dom_lint.context_violation(rows[heads[0]][1] - {"h2"}, allow_own=False):
        return "the page has no single heading for its compatible devices"
    start = heads[0] + 1
    end = next((i for i in range(start, len(rows)) if {"h1", "h2", "h3", "h4", "h5", "h6"} & rows[i][1]), len(rows))
    # The list is in a collapsed section. Require the whole run of names, in order,
    # so a menu, an exception or an adjacent list cannot supply an extra machine.
    if ([plain(t) for t in lines[start:end]] != [plain(d["name"]) for d in devices]
            or any(dom_lint.context_violation(flags - {"hidden"}, allow_own=False) for _, flags in rows[start:end])):
        return "the compatible devices section does not repeat the product's own list"
    return None


def problems(field, claim, doc, data, lines, rows, others, url, source_type):
    """Reasons this accessory page does not prove the claim. Empty when it does. `rows` is dom_lint.index_document(data)[0]."""
    at = FIELD.match(field)
    if not at:
        return ["a device list can only support the part number of a consumable or part"]
    if source_type != "oem_web" or doc.get("brand") != "karcher":
        return ["a device list needs the maker's own page for the accessory"]
    n, number = device_loc(claim.get("loc"))
    if number != str((doc.get("model_number") or {}).get("v")):
        return ["the device list loc names another machine than this page's"]
    why = page_problem(url, data, lines, rows, n) or fit_problem(data, lines, rows, number, own_name(doc))
    if why:
        return [why]
    if claim.get("quote") != lines[n - 1] or str(claim.get("v")) != _ORDER.fullmatch(lines[n - 1])[1]:
        return ["the order number line does not match the claim"]
    if str(claim.get("v")) in {str(code) for code in others}:
        return ["the part number is another machine's order number"]
    entry = (doc.get(at[1]) or [])[int(at[2])]
    if (at[1], entry.get("kind") or entry.get("category")) != kind(lines[n - 2])[:2]:
        return ["the entry is filed as another kind of part than the page's heading names"]
    return []


def find(doc, pages, others):
    """[(list, entry)] for the accessories whose saved pages list this machine. `pages` is {source key: (url, data, lines, rows, n)}."""
    out, seen = [], set()
    number = str((doc.get("model_number") or {}).get("v"))
    # A US machine is quoted from the US page where there is one.
    names = {}  # one country's page may print the type code (KFI 4410) and another's only "Replacement Filter for WD 4"
    for _url, _data, lines, _rows, n in pages.values():
        names.setdefault(_ORDER.fullmatch(lines[n - 1])[1], set()).add(label(lines[n - 2]))
    order = sorted(pages, key=lambda key: (("/us/" in pages[key][0]) != (doc.get("region") == "US"), key))
    for key in order:
        url, data, lines, rows, n = pages[key]
        v = _ORDER.fullmatch(lines[n - 1])[1]
        if v in seen or v in {str(code) for code in others} or fit_problem(data, lines, rows, number, own_name(doc)):
            continue
        seen.add(v)
        group, what, _name = kind(lines[n - 2])
        claim = {"v": v, "src": key, "loc": f"line {n}, device list {number}", "quote": lines[n - 1], "conf": "high",
                 "note": "Kärcher's page for this accessory lists this machine and its order number as compatible."}
        name = min((x for x in names[v] if "KFI" in x), default=label(lines[n - 2]))
        out.append((group, {"kind": what, "name": name, "part_number": claim} if group == "consumables" else {"name": name, "category": what, "part_number": claim}))
    return out


def missing(doc, found):
    """The accessories whose numbers this page does not have yet."""
    known = {str((e.get("part_number") or {}).get("v")) for g in ("consumables", "parts") for e in doc.get(g) or []}
    return [(g, e) for g, e in found if e["part_number"]["v"] not in known]


def load_pages(registry, read):
    """{source key: (url, data, lines, rows, order number line)} for every saved accessory page that can prove a fit."""
    import dom_lint
    import verify_quotes as quotes
    out = {}
    for key, entry in registry.items():
        if not key.startswith("karcher-accessory-") or entry.get("source_type") != "oem_web" or not (data := read(key)):
            continue
        lines, rows = quotes.extract_lines(data), dom_lint.index_document(data)[0]
        n = next((i for i, line in enumerate(lines, 1) if _ORDER.fullmatch(line)), 0)
        if not page_problem(entry.get("url"), data, lines, rows, n):
            out[key] = (entry["url"], data, lines, rows, n)
    return out


def main(argv=None):
    import yaml
    import box_list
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
        path = os.path.join(sources.ROOT, "data", "models", "karcher", ident + ".yaml")
        if not os.path.exists(path):
            parser.error(f"no Kärcher model page {ident}")
        with open(path, encoding="utf-8") as stream:
            text = stream.read()
        doc = yaml.safe_load(text)
        found = find(doc, pages, quotes.other_brand_codes(doc, catalog))
        new = missing(doc, found)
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
