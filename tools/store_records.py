#!/usr/bin/env python3
"""Replacement parts in the maker's own store list (a saved products.json).

A store record is one product: an id, a title and its stock numbers. A filter whose title names the machine
("MOVA Dust Box Filter for P50 Pro Ultra / P10 Pro Ultra") is the maker saying what fits. Two claims can use one:

  replacement_name   the title itself
  part_number        the record's only stock number, or a number the title prints

A brush or battery without a usable stock number is recorded by its title alone.

The vacuum's own record can support its `model_number` and `type_basis` too ("Dreame D20 Plus Robot Vacuum").
All of them carry the loc `store record ID`. The quote is the whole title, or the whole stock number.

When the title names no model, the fit list in the record's description can ("Compatible with models 2203F, 1713F").
The loc is then `store record ID, fit list`. Hoses, wands, tanks, tools, gaskets and chargers are filed from such a list only.

On a Tier C page, a part the maker sells for exactly this model can support its `model_number` as well: the maker
names the model. It says nothing about the type.

The title or list must name this page's model as a complete entry. "L40 Ultra Gen 2" does not name the L40 Ultra,
and "X40 Series" names no single model. Titles of machines, bundles and member offers are refused.
verify_quotes.py calls `problems` for every claim with such a loc.

  EVIDENCE_DIR=... python3 tools/store_records.py MODEL_ID...           # print what the saved lists offer
  EVIDENCE_DIR=... python3 tools/store_records.py --write MODEL_ID...   # add it to pages that lack that kind of part
"""
import argparse
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SOURCES = {"oem_web", "mfr_product_page_auto"}
FIELD = re.compile(r"(consumables|parts)\[\d+\]\.(part_number|replacement_name)\Z|(model_number|type_basis)\Z")
_LOC = re.compile(r"store record (\d+)(, fit list)?\Z")
# "Compatible with Dreame robot vacuums: X60 Ultra, L60 Ultra", up to the end of the sentence or block
_FIT = re.compile(r"(?i)((?:[^\s|.]+ ){0,3})\b(?:compatible (?:with|for|models?:)|applicable to:?|fits|suitable (?:only )?for|works with|for use with|designed for)(?:\b|(?<=:)) ?([^|.;●\[:]*:\s*(?:\|\s*)+[^|.;●\[]+|(?<=:) ?(?:\|\s*)+[^|.;●\[]+|[^|.;●\[]+)")
# "| Compatible Models | | | FLOOR ONE S7 Pro | | FLOOR ONE i6 Stretch | | | Check the model name ...": a heading, then one name per list item
_HEADED = re.compile(r"(?i)(?:\A|\|)\s*compatible models?\s*\|([^\n]*)")
_HEADED_ITEM = re.compile(r"(?=[^|]*\d)[A-Z][\w®™+-]*(?: [\w®™+-]+){0,6}")
_NOT_A_LIST = re.compile(r"(?i)\b(?:not|except|excluding|most|all|other than|similar)\b")
# What a part title may call the part. Every other word means the title is about something else.
_PART_WORDS = set("""accessory accessories anti antitangle assembly auxiliary bag bags base battery belt belts bin box bristle brush brushes canister cartridge
clean cleaning cloth cloths container cover detangling dirty disposable drive dual dust edge exhaust filter filters flat foam foot front guard hepa high efficiency
kit lid main microfiber mop mops motor multi nozzle pack packs pad pads pair pcs performance post pre pro premium reusable replacement roll roller
rolling rotating rubber side soft solution spare steam sterilizing tangle tangling tank tray tri cut triple velvet washable water wet with and dustbin 2 in 1 of the for x
surface dusting deshedding dock multifunctional replaceable floating zero module set media final standard filtration inlet style""".split())
_KINDS = (  # first match wins; (pattern, list on the page, kind or category)
    (r"\b(?:cover|guard|tray|lid|housing|retainer|base|grill|bottom|cup|door|latch|spring|hinge)\b|\bcap assembly\b", None, None),
    (r"\b(?:multi surface|floor)(?: \w+)? (?:cleaning )?(?:solution|cleaner|formula|detergent)\b", "consumables", "floor_detergent"),
    (r"\bfilter (?:replacement )?(?:kit|set|pack)\b", "consumables", "filter"),
    (r"\bkit\b", "parts", "other"),
    (r"\b(?:dust|vacuum|filter|filtration) ?bags?\b|\bdust collection bags?\b|\bbags?$", "consumables", "bag"),
    (r"\bfilters?\b", "consumables", "filter"),
    (r"\bside brush(?:es)?\b", "parts", "other"),
    (r"\bmop(?:ping|s)? (?:pads?|cloths?|rollers?)\b|\broller mops?\b|\b(?:microfib(?:er|re)|steam mop)\b.*\bpads?\b", "consumables", "mop_pad"),
    (r"\bbrush ?rolls?\b|\broll(?:er|ing)? brush(?:es)?\b|\bbrush rollers?\b|\bmain brush(?:es)?\b|\b(?:tricut|rubber) brush\b|\bduobrush\b", "parts", "brush_roll"),
    (r"\bbelts?\b", "consumables", "belt"),
    (r"\bbattery\b", "parts", "battery"),
    (r"\bdustbin\b", "parts", "other"),
    (r"\bdirty (?:water )?tank\b", "parts", "recovery_tank"),
    (r"\b(?:clean|solution|water) tank\b", "parts", "solution_tank"),
)
# Parts filed only from a fit list. Each pattern has to end the part phrase: a "tank gasket" is a gasket, a "nozzle cover" neither.
_SPARES = (
    (r"(?:gasket|seal)s?", "seal"),
    (r"hose", "hose"),
    (r"(?:wand|extension tube)s?", "wand"),
    (r"(?:power nozzle|power ?head|motorized brush)", "power_head"),
    (r"upholstery(?: \w+)? tool", "upholstery_tool"),
    (r"(?:(?:crevice|turbo|pet|stair|stain|surface|hose) tool|(?:dusting|scrub) brush)", "attachment"),
    (r"(?:nozzle|floor tool|carpet tool)", "floor_tool"),
    (r"(?:dirt|dirty|recovery|dirty water) tank", "recovery_tank"),
    (r"(?:clean|solution|water|clean water|formula) tank", "solution_tank"),
    (r"(?:dirt|dust) ?(?:cup|bin)", "other"),
    (r"tank cap", "other"),
    (r"(?:castor|caster|rear|front)? ?wheels?", "wheel"),
    (r"power cord", "cord"),
    (r"(?:battery )?charger", "electrical"),
    (r"batter(?:y|ies)", "battery"),
)
# "Compatible with models 3861F & 3861P", "Fits models: | FH15000V | FH15010V", "works with the 12\" Upright (CH90600V, CH91600V)"
_CODE = r"(?=[A-Za-z]*\d[A-Za-z0-9]*\d{2})[A-Za-z0-9]{4,}(?:-[A-Za-z0-9]+)*(?![A-Za-z0-9])"
_LEAD = re.compile(rf"(?i)\b(?:fits?|compatible|suited|suitable|for|works? (?:with|on))\b([^|.●]{{0,110}}?)[\s:;(|]*(?:(?<=\| )(?:[A-Z][\w®™]*\s+){{1,5}}?)?(?<![\w-])(?={_CODE})")
_NEXT = re.compile(rf"(?:\s*(?:[,/&|;]|\band\b|\bor\b))+\s*((?:[A-Z][\w™®'’+-]*\s+(?:and |& )?){{0,6}}?(?:models?:?\s+)?)({_CODE})")
_FULL = re.compile(r"[A-Z]{1,3}\d{4,}[A-Z]*\Z")  # codes printed with only a space between them: "BH55400V BH55440VCD"
_NOT_FIT = re.compile(r"(?i)\b(?:not|except|excluding|most|other than|similar|unlike|replac(?:es|ed)|part|parts|item|sku|type|style|catalog|number(?!s?:? *$)|batter(?:y|ies)|beginning|starting|serial|series|before|after|manufactured|older|newer|filters?|bags?|belts?)\b")
_GONE = re.compile(r"(?i)\bdiscontinued|no longer (?:available|sold)|superseded")
# Words that belong to a model name, so "Aqua10 Ultra Roller Cleaning Kit" is not read as a roller kit for the Aqua10 Ultra.
_NAME_WORDS = set("pro ultra plus max mini pure station master complete combo mix lite edge omni turbo roller flow sonic slim curv series ce ae fe pe se ve sa".split())
_NAME_HYPHEN = re.compile(r"(?i)(?<= )(" + "|".join(sorted(_NAME_WORDS, key=len, reverse=True)) + r")[-–](?=[a-z])")
_MACHINE = re.compile(r"(?i)\s*\b(?:robot(?:ic)? vacuums?(?: cleaners?)?(?: (?:and|&) mops?)?|robot|wet (?:and |& )?dry vacuums?(?: cleaners?)?|(?:cordless |upright |stick |canister |handheld |hand )*vacuums?(?: cleaners?)?|vacuum mop)\s*$")
_COUNT = re.compile(r"(?i)\s*[\[(]?\s*(?:x\s*\d+|\d+\s*[- ]?(?:x|packs?|pcs|pieces|count|pairs?))\s*[\])]?\s*$|\s*\*\s*\d+\s*(?:pcs)?\s*$")
_OFFER = re.compile(r"(?i)membership|bundle|group buy|exclusive|gift|refurbished|warranty|for business|app only|free\b|point program|unboxed|live only| \+ ")
_STOCK = re.compile(r"(?=(?:.*\d){4})[A-Z0-9]+(?:-[A-Z0-9]+)*\Z", re.I)
_SHORT_STOCK = re.compile(r"(?!BUNDLE|KIT|SET|PACK)(?=.{5})[A-Z]{2,}\d+[A-Z0-9]*\Z")  # BLACK+DECKER's "BSVF1", "PVF110"


def record_loc(loc):
    m = _LOC.match(str(loc or ""))
    return int(m[1]) if m else None


def _text(body):
    """A description as one line, with | where a paragraph, list item or line break ends."""
    text = re.sub(r"(?i)<(?:/p|/li|/div|/h\d|/tr|/td|br)\b[^>]*>", " | ", str(body or ""))
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def records(data):
    """{id: (title, sorted stock numbers, description)} for a saved products.json, or {} for anything else."""
    if data[:1] not in (b"{", b"["):
        return {}
    try:
        doc = json.loads(data)
    except ValueError:
        return {}
    items = doc.get("products") if isinstance(doc, dict) else doc
    out = {}
    for p in items if isinstance(items, list) else []:
        if isinstance(p, dict) and isinstance(p.get("id"), int) and isinstance(p.get("title"), str):
            stock = sorted({str(v["sku"]).strip() for v in p.get("variants") or [] if isinstance(v, dict) and v.get("sku")})
            out[p["id"]] = (p["title"], stock, _text(p.get("body_html")))
    return out


def handles(data):
    """{id: handle} for a saved products.json: the last part of each product's address, /products/HANDLE."""
    if not records(data):
        return {}
    doc = json.loads(data)
    return {p["id"]: p["handle"] for p in (doc.get("products") if isinstance(doc, dict) else doc)
            if isinstance(p, dict) and isinstance(p.get("id"), int) and isinstance(p.get("title"), str) and isinstance(p.get("handle"), str)}


def key(name):
    """A model name for comparison: "L10s Ultra Gen2" and "l10s ultra gen 2" are one name."""
    s = re.sub(r"[®™©]", "", str(name or "").casefold())
    s = re.sub(r"\bgen(?:eration)?[. ]*(\d)", r"gen\1", s)
    return re.sub(r"[^a-z0-9+]+", " ", s).strip()


def _unbrand(text, brand):
    """The text without the maker's name in front. The brand id is "shopvac"; titles print "Shop-Vac"."""
    letters = r"[\s&+-]*".join(re.escape(c) for c in str(brand or "").casefold() if c.isalnum())
    return re.sub(rf"(?i)^\s*(?:the )?{letters}(?![a-z0-9])\s*", "", text) if letters else text


def _strip(name, brand):
    return key(_unbrand(str(name), brand))


def _entry(name, brand):
    """One entry of a title's list as a model name. "SpotClean ProHeat SmartMix 3924H" is the 3924H: words, then one code."""
    s = _strip(_MACHINE.sub("", re.sub(r"(?i)^(?:upright|canister|cordless|robot|stick|hand) vacuum\s+", "", name)), brand)
    m = re.fullmatch(r"[a-z ]+ (\d{4,5}[a-z]?)", s)
    return m[1] if m else s


def page_names(doc):
    """The names this page has evidence for: its model number and aliases. One word needs a digit: "Dyad Pro" is a model, "Dyad" may be a range."""
    rows = [doc.get("model_number")] + list(doc.get("covered_model_numbers") or []) + list(doc.get("aliases") or [])
    names = {_strip(r["v"], doc.get("brand")) for r in rows if isinstance(r, dict) and r.get("v") is not None}
    return {n for n in names if (re.search(r"\d", n) or " " in n) and len(n.replace(" ", "")) >= 3}


def _is_part(text):
    words = re.findall(r"[a-z]+|\d+", _COUNT.sub("", text.casefold()).replace("hepa", " hepa "))
    return bool(words) and all(w in _PART_WORDS or w.isdigit() and int(w) < 13 for w in words if w not in ("l", "ml")) and kind(text) is not None


def kind(part):
    """(list on the page, kind or category) for the part phrase of a title."""
    text = re.sub(r"[^a-z0-9]+", " ", part.casefold()).strip()
    for pattern, group, what in _KINDS:
        if re.search(pattern, text):
            return (group, what) if group else None
    return None


def parse(title, brand):
    """(part phrase, {model names}) for a title that offers a part for named machines, else None."""
    text = re.sub(r"\s+", " ", title).strip()
    if _OFFER.search(text):
        return None
    text = _COUNT.sub("", re.sub(r"[®™©]", "", text))
    m = re.fullmatch(r"(.+?) (?:- )?(?:compatible with|for|fits)(?: the)? (.+)", text, re.I) or re.fullmatch(r"(.+?)\s*\(([^()]+)\)", text)
    if m:
        part, names = m[1], re.split(r"\s*(?:/|,|&|\band\b)\s*", m[2])
        part = _unbrand(part, brand)
        part = re.sub(r"(?i)^(?:genuine|official|original)\s+", "", part)
        part = re.sub(r"(?i)^robot vacuum(?: and mop)?\s+", "", part)
        number = re.fullmatch(r"(.+?) (\d{5,})", part)  # "Belt 1608840 for Upright Vacuum SC5900A"
        if number:
            part = number[1]
        return (part, {_entry(n, brand) for n in names if n.strip()}) if _is_part(part) else None
    return None


def _is_name(words):
    return any(c.isdigit() for c in words[0]) or len(words) > 1 and any(c.isdigit() for c in words[1])


def lead_name(title, brand):
    """The same for a title that starts with the names: "Dreame L10s Ultra/L20 Ultra Dust Bags (3-pack)"."""
    if _OFFER.search(title):
        return None
    text = _unbrand(re.sub(r"[®™©]", "", re.sub(r"\s+", " ", title).strip()), brand)
    text = _NAME_HYPHEN.sub(r"\1 - ", text)  # "P10 Pro-Roller Brush" is a roller brush for the P10 Pro, not a pro roller brush for the P10
    for text in (text, re.split(r" [–-] ", text)[0]):  # "NEC490BL Dust Bag – 5-Pack Genuine Replacement Bags"
        *first, last = re.split(r"\s*/\s*", _COUNT.sub("", text))
        words = last.split(" ")
        for n in range(len(words) - 1, 0, -1):
            tail = words[1:n]
            if not _is_name(words[:n]) or not all(any(c.isdigit() for c in w) or w.casefold() in _NAME_WORDS or w.casefold() == "gen" for w in tail):
                continue
            rest = re.sub(r"(?i)^(?:-|–|robot vacuum|(?:cordless |stick )*vacuum|\s)+", "", " ".join(words[n:]))
            if _is_part(rest):
                return rest, {_strip(x, brand) for x in first + [" ".join(words[:n])]}
    return None


def fit_list(description, brand):
    """The model names in a description's fit lists. "most models" and "not compatible with" are no list."""
    out = set()
    for m in _FIT.finditer(description):
        if _NOT_A_LIST.search(m[0]):
            continue
        names = re.split(r"(?i)\b(?:specifications?|note|please|part number|cordless|this replacement)\b", m[2])[0]
        for entry in re.split(r"\s*(?:/|,|&|\||\band\b|\bor\b|:|\bmodels?\b)\s*", names):
            entry = re.sub(r"[()®™©]", " ", entry).strip()
            if re.search(r"\d", entry):
                out.add(_entry(entry, brand))
    for m in _HEADED.finditer(description):
        for item in filter(None, (part.strip() for part in m[1].split("|"))):
            if not _HEADED_ITEM.fullmatch(item) or _NOT_A_LIST.search(item):
                break  # the list ends at the first line that is not one name
            out.add(_entry(re.sub(r"[®™©]", "", item), brand))
    return out


def coded_list(description):
    """The model codes printed one after another behind "fits", "compatible with" or "for". A name, a series or a version
    ("VFB511B 0201") is no code, and a sentence with "not", "except" or a serial number is no list."""
    out = set()
    for lead in _LEAD.finditer(description):
        first = re.compile(_CODE).match(description, lead.end())
        between = lead[1]
        earlier = re.split(r"[|.●]", description[:lead.start()])[-1]  # "nozzle not compatible with hoses such as VWM510"
        if re.search(r"(?i)\b(?:not|never|cannot|except|unlike)\b|n[’']t\b", earlier) or _NOT_FIT.search(between) or first[0].isdigit() and not re.search(r"(?i)\bmodels?\b", between):
            continue
        codes, at = [first[0]], first.end()
        while True:
            version = re.compile(r"\s+\d{3,4}(?![\w-])").match(description, at)
            if version and codes[-1]:  # "VFB511B 0201" is one version of the machine
                codes[-1], at = "", version.end()
            more = _NEXT.match(description, at)
            if more and not _NOT_FIT.search(more[1]):
                codes.append(more[2])
                at = more.end()
                continue
            beside = re.compile(rf"\s+({_CODE})").match(description, at)
            if beside and codes[-1] and _FULL.match(codes[-1]) and _FULL.match(beside[1]):
                codes.append(beside[1])
                at = beside.end()
                continue
            break
        rest = re.split(r"[|.●]", description[at:], maxsplit=1)[0]
        if re.match(r"\s*(?:\d|series\b|[+*])", rest, re.I):
            codes.pop()
        if re.search(r"(?i)\b(?:not|except|excluding|serial|manufactured|before|after|only if)\b", rest):
            continue
        out |= {c.casefold() for c in codes if c}
    return out


def spare(part):
    """The category of a hose, tank, tool or other spare whose name ends the part phrase, or None."""
    text = " ".join(re.sub(r"[^a-z0-9]+", " ", part.casefold()).split())
    text = re.sub(r" (?:assembly|assy|asm|kit|comp)(?: comp)?\Z", "", re.split(r" (?:with|w) ", text)[0])
    return next((what for pattern, what in _SPARES if re.search(rf"(?:^|\s){pattern}\Z", text)), None)


def filed(part, typ=None):
    """(list on the page, kind or category) for the part phrase of a record with a fit list. On a dry vacuum a "dirt tank" is its dust bin."""
    if re.search(r"(?i)\btank\s*(?:&|and)\s*filter\b", part):
        return None
    what = spare(part)
    if what == "recovery_tank" and typ in ("upright", "canister", "stick"):
        what = "other"
    return ("parts", what) if what else kind(part)


def _part_title(title, brand):
    """The part phrase of a title that need not name a model: "Multi Surface Brush Roll for CrossWave MAX"."""
    if _OFFER.search(title):
        return None
    head = re.split(r" for | [–-] | \(|, ", _unbrand(re.sub(r"[®™©]", "", " ".join(title.split())), brand))[0]
    head = re.sub(r"(?i)^robot(?:ic)? vac(?:uum)?(?: and mop)? ", "", head)
    return head if filed(head) and not _MACHINE.search(head) else None


def offer(title, doc, description=None):
    """The part phrase when the title offers a part for exactly this page's model, else None. With a description, its fit list decides."""
    brand = str(doc.get("brand") or "")
    squash = lambda names: {n.replace(" ", "") for n in names}  # "F25LT" and "F25 LT" are one name
    if description is not None:
        part = _part_title(title, brand)
        if not part or _GONE.search(description):
            return None
        return part if squash(fit_list(description, brand) | coded_list(description)) & squash(page_names(doc)) else None
    got = parse(title, brand) or lead_name(title, brand)
    return got[0] if got and squash(got[1]) & squash(page_names(doc)) else None


def is_machine(title, doc):
    """True when the title is this page's vacuum itself: "Roborock Qrevo S Pro Robot Vacuum and Mop - 18,500 Pa Suction"."""
    head = re.split(r" [–-] | with |, ", re.sub(r"[®™©]", "", re.sub(r"\s+", " ", title).strip()))[0]
    names = {n.replace(" ", "") for n in page_names(doc)}
    return bool(_MACHINE.search(head)) and not _OFFER.search(title) and _entry(head, doc.get("brand")).replace(" ", "") in names


def own_stock(title, stock, doc):
    """True when the record sells this page's vacuum under its exact model number: "SUMMITSERIES Cordless Stick Vacuum", stock number BHFEA640WG."""
    return stock == [str((doc.get("model_number") or {}).get("v"))] and not _OFFER.search(title) and kind(_unbrand(title, str(doc.get("brand")))) is None


def _type_word(title, doc, value):
    import verify_quotes
    return verify_quotes.form_word_in(title, doc.get("type")) and " ".join(str(value).split()).casefold() in " ".join(title.split()).casefold()


def stock_number(title, stock):
    """The record's one stock number, or the number printed in a title that has no stock number."""
    if len(stock) == 1:
        whole = re.search(rf"(?<![\w-]){re.escape(stock[0])}(?![\w-])", title) and re.fullmatch(r"[A-Z]+\d*", stock[0])  # "..., VDBP"
        return stock[0] if whole or _STOCK.match(stock[0]) or _SHORT_STOCK.match(stock[0]) else None
    printed = re.findall(r"(?<!\S)\d{5,}(?!\S)", title)
    return printed[0] if not stock and len(printed) == 1 else None


def problems(field, node, doc, data, source, source_type):
    """Reasons this part claim is not supported by the store record its loc names. Empty when it is."""
    m = FIELD.search(field)
    if not m:
        return ["a store record can only support a part number, a replacement name, the model number or the type"]
    if source_type not in SOURCES or not str(source).startswith(str(doc.get("brand")) + "-"):
        return ["the store list is not this maker's own"]
    got = records(data).get(record_loc(node.get("loc")))
    if not got:
        return ["no such store record"]
    title, stock, description = got
    listed = str(node.get("loc")).endswith("fit list")
    if m[3] and not listed and own_stock(title, stock, doc):
        if m[3] == "model_number" and node.get("quote") == node.get("v") == stock[0]:
            return []
        if m[3] == "type_basis" and node.get("quote") == title and _type_word(title, doc, node.get("v")):
            return []
    if m[3] == "model_number" and doc.get("tier") == "C" and not listed and node.get("quote") == title and offer(title, doc) is not None:
        return [] if _strip(node.get("v"), doc.get("brand")).replace(" ", "") in {n.replace(" ", "") for n in (parse(title, doc["brand"]) or lead_name(title, doc["brand"]))[1]} else ["the store title does not list this model number"]
    if m[3]:
        if listed or node.get("quote") != title or not is_machine(title, doc):
            return ["the store title is not this vacuum's own"]
        if m[3] == "type_basis":
            import verify_quotes
            return [] if verify_quotes.form_word_in(title, doc.get("type")) else [f"the store title has no form word for type {doc.get('type')}"]
        return [] if key(node.get("v")).replace(" ", "") in key(title).replace(" ", "") else ["the store title does not print the model number"]
    if offer(title, doc, description if listed else None) is None:
        return [f"the store {'description' if listed else 'title'} does not offer a part for exactly this model"]
    v, quote = str(node.get("v")), node.get("quote")
    if m[2] == "replacement_name":
        return [] if v == quote == title else ["a replacement name must be the whole store title"]
    number = stock_number(title, stock)
    if key(v).replace(" ", "") in {n.replace(" ", "") for n in page_names(doc)}:
        return ["the part number is this vacuum's own model number"]
    if number is None or v != number:
        return ["the part number is not the record's only stock number"]
    return [] if quote in (title, number) and number in quote else ["the quote must be the whole stock number or the title that prints it"]


def label(part):
    """Own-words name for the part: "Dust Bag*6 pcs" is "Dust bag", "3 Packs Dust Bags" is "Dust bags, 3-pack"."""
    part = part.lower() if part.isupper() else part
    part = re.sub(r"(?i)\bassy\b", "assembly", re.sub(r"(?i)\s+comp\Z", "", part))
    pack = re.match(r"(?i)(\d+) packs? (?=[a-z])", part)
    if pack:
        return f"{label(part[pack.end():])}, {pack[1]}-pack"
    whole, part = part, re.sub(r"(?<=\w) [A-Z]+\d+\b[^,]*/.*", "", part)  # "Flat Mop Pad D20 Pro Plus/D20 Plus"
    if not any(w in _PART_WORDS for w in re.findall(r"[a-z]+", part.casefold())):  # "FLOOR ONE S9 Artist Pro/Steam Replacement Brush Roller": the part comes last
        words = whole.split(" ")
        part = next((t for n in range(1, len(words)) if "/" not in (t := " ".join(words[n:])) and not re.search(r"\d", t) and _is_part(t)), part)
    text = re.sub(r"(?i)\(.*|\s*\*\s*\d+.*|\breplacement\b", " ", part)
    text = " ".join(w if w.isupper() and len(w) > 1 else w.lower() for w in text.split()).strip(" -")
    return text[:1].upper() + text[1:]


def find(doc, lists, registry):
    """[(group, entry)] for the parts the maker's saved store lists offer for this page's model. `lists` is {source key: bytes}."""
    out, seen = [], set()
    for source, data in lists.items():
        extra = {"method": "shopify_json", "retrieved": str(registry[source].get("retrieved"))} if doc.get("tier") == "B" else {}
        for ident, (title, stock, description) in records(data).items():
            part = offer(title, doc)
            listed = part is None
            part = offer(title, doc, description) if listed else part
            number = stock_number(title, stock) if part else None
            if number and key(number).replace(" ", "") in {n.replace(" ", "") for n in page_names(doc)}:
                continue
            if not part or (title in seen) or (number and number in seen):
                continue
            seen |= {title, number}
            group, what = filed(part, doc.get("type")) if listed else kind(part)
            why = {"note": "The fit list in the product description names this model."} if listed else {}
            claim = lambda v: {"v": v, "src": source, "loc": f"store record {ident}" + ", fit list" * listed, "quote": v, "conf": "high", **why, **extra}
            if group == "parts" and number:
                out.append((group, {"name": label(part), "category": what, "part_number": claim(number), "notes": f"Store title: {title}"}))
            elif group == "parts" and not re.search(r"(?i)\bkit\b", part):  # without a number, "Replacement Kit" says too little
                out.append((group, {"name": label(part), "category": what, "replacement_name": claim(title)}))
            elif group == "consumables":
                out.append((group, {"kind": what, "name": label(part), **({"part_number": claim(number)} if number else {}), "replacement_name": claim(title)}))  # the title is the maker's name for it
    return out


def missing(doc, found):
    """The entries this page can take: a kind of part it has no numbered or named entry for yet."""
    have = {(g, i.get("kind") or i.get("category")) for g in ("consumables", "parts") for i in doc.get(g) or []
            if (i.get("kind") or i.get("category")) != "other" and (i.get("part_number") or i.get("replacement_name") or i.get("type_code"))}
    side = lambda i: re.search(r"(?i)side brush", str(i.get("name")))
    if any(side(i) and (i.get("part_number") or i.get("replacement_name")) for i in doc.get("parts") or []):
        found = [(g, e) for g, e in found if not side(e) or e.get("part_number")]
    known = {str((i.get("part_number") or {}).get("v")) for g in ("consumables", "parts") for i in doc.get(g) or []}
    return [(g, e) for g, e in found if (g, e.get("kind") or e.get("category")) not in have and str((e.get("part_number") or {}).get("v")) not in known - {"None"}]


def add(text, entries):
    """Page text with the entries appended to its lists. Every other line stays as it was."""
    import yaml
    out = text
    for group in ("consumables", "parts"):
        new = [e for g, e in entries if g == group]
        if not new:
            continue
        body = yaml.safe_dump(new, sort_keys=False, allow_unicode=True, width=10**6)
        block = re.search(rf"(?m)^(?:{group}|\"{group}\"):(?: \[\]| null)?[ ]*\n(?:(?:[ -].*)?\n)*", out)  # some pages quote their keys
        if block:
            first = block[0].splitlines()[0]
            pad = re.search(r"(?m)^( *)- ", block[0])
            body = "".join((pad[1] if pad else "") + line + "\n" for line in body.splitlines())
            kept = f"{group}:\n" if first.strip('"').replace('"', "") != f"{group}:" else block[0]
            out = out[:block.start()] + kept + body + out[block.end():]
        else:
            out = out.rstrip("\n") + f"\n{group}:\n" + body
    before, after = yaml.safe_load(text), yaml.safe_load(out)
    want = {**before, **{g: (before.get(g) or []) + [e for x, e in entries if x == g] for g in {g for g, _ in entries}}}
    if after != want:
        raise ValueError("adding the parts would change something else on the page")
    return out


def main(argv=None):
    import yaml
    import sources
    import verify_quotes as quotes
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="add the parts the page lacks")
    parser.add_argument("ids", nargs="+", metavar="MODEL_ID")
    args = parser.parse_args(argv)
    registry = sources.load_sources(include_auto=True)
    paths = {name[:-5]: os.path.join(folder, name) for folder, _dirs, names
             in os.walk(os.path.join(sources.ROOT, "data", "models")) for name in names}
    cache = {}
    for ident in args.ids:
        if ident not in paths:
            parser.error(f"no model page {ident}")
        with open(paths[ident], encoding="utf-8") as stream:
            text = stream.read()
        doc = yaml.safe_load(text)
        brand = doc["brand"]
        if brand not in cache:
            keys = [k for k, q in registry.items() if k.startswith(brand + "-") and q.get("source_type") in SOURCES and "products.json" in str(q.get("url"))]
            cache[brand] = {k: data for k in sorted(keys) if (data := quotes.evidence_bytes(registry[k].get("sha256"), {}))}
        found = find(doc, cache[brand], registry)
        new = missing(doc, found)
        for group, e in found:
            print(ident, group, e["name"], (e.get("part_number") or {}).get("v", "-"), (e.get("replacement_name") or {}).get("v") or e.get("notes"), "" if (group, e) in new else "(page has one)", sep="\t")
        if args.write and new:
            text = add(text, new)  # made first: opening the file empties it
            with open(paths[ident], "w", encoding="utf-8") as stream:
                stream.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
