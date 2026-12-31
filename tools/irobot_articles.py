"""German iRobot colour variants and metric robot rows. Quotes always come from the printed article.

A shared variant list also includes machines with a different dock. Compare the complete names
from both pages and both variant records. Only the last colour word may differ.
"""
import html
import json
import re

import dom_lint

_LOC = re.compile(r"line (\d+), iRobot article (\d+)\Z")
_URL = re.compile(r"https://www\.irobot\.de/de_DE/(roomba-[a-z0-9-]+)/([A-Z]\d{6})\.html\Z")
_NAME = re.compile(r"Roomba® ([A-Z]?\d+\+?) Combo Roboter( \+ AutoEmpty™ Dock)? – (Schwarz|Weiß)\Z")
_VARIANTS = re.compile(r"""variants:\s*JSON\.parse\('([^']+)'\)""")
_PRODUCT = re.compile(r'product:\{\s*name:\s*"([^"]+)"')
_METRIC = {
    "specs.weight_kg": (2, r"Gewicht des Roboters \(kg\): (\d+(?:,\d+)?)", "kg"),
    "specs.dimensions": (3, r"Abmessungen des Roboters \(cm\): (\d+(?:,\d+)? \(L\) x \d+(?:,\d+)? \(B\) x \d+(?:,\d+)? \(H\))", None),
    "specs.battery": (4, r"Akkutyp: (Lithium-Ionen)", None),
}


def article_loc(loc):
    return _LOC.fullmatch(str(loc or ""))


def _name(text):
    return " ".join(html.unescape(text).split())


def _variants(data, title):
    """Only the selected product's one variant array. Decode the two string layers without evaluating JS."""
    text = data.decode("utf-8", "replace")
    names, records = _PRODUCT.findall(text), _VARIANTS.findall(text)
    if len(names) != 1 or _name(names[0]) != title or len(records) != 1:
        return {}
    try:
        escaped = records[0].replace(r"\x7b", "{").replace(r"\x7d", "}")
        variants = json.loads(json.loads('"' + escaped + '"'))
    except ValueError:
        return {}
    result = {}
    if not isinstance(variants, list):
        return {}
    for row in variants:
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("page_id_variant", "url", "name")):
            return {}
        code = row["page_id_variant"]
        match = _URL.fullmatch(row["url"])
        if not match or match[2] != code or code in result:
            return {}
        result[code] = (_name(row["name"]), row["url"])
    return result


def _article(sid, code, registry, lines_for):
    entry = registry.get(sid) or {}
    url = entry.get("url") or ""
    match = _URL.fullmatch(url)
    if entry.get("source_type") != "oem_web" or not match or match[2] != code:
        return None
    saved = lines_for(sid)
    if not saved:
        return None
    data, lines = saved
    rows, titles = dom_lint.index_document(data)
    heads = [i for i, (_, flags) in enumerate(rows) if "h1" in flags]
    numbers = [i for i, text in enumerate(lines) if text.startswith("Artikelnr.")]
    if len(rows) != len(lines) or len(heads) != 1 or len(numbers) != 1 or numbers[0] != heads[0] + 2:
        return None
    h, k = heads[0], numbers[0]
    if any(dom_lint.context_violation(rows[i][1], allow_own=i == h) for i in range(h, k + 1)):
        return None
    title = lines[h]
    model = _NAME.fullmatch(title)
    if not model or titles != [title] or lines[k] != f"Artikelnr. {code} {code.lower()}":
        return None
    variants = _variants(data, title)
    if variants.get(code) != (title, url):
        return None
    return model, variants, k, lines, rows


def problem(field, claim, doc, registry, lines_for):
    """Return the first reason the article does not support this exact field."""
    model = doc.get("model_number") or {}
    code = model.get("v")
    sid = model.get("src")
    loc = article_loc(claim.get("loc"))
    if not loc or doc.get("kind") != "model" or doc.get("brand") != "irobot" or doc.get("type") != "robot":
        return "an iRobot article requires a robot model page"
    n, k = int(loc[1]) - 1, int(loc[2]) - 1
    primary = _article(sid, code, registry, lines_for)
    if not primary or model.get("quote") != primary[3][primary[2]]:
        return "the primary article does not identify this robot"
    name, variants, number, lines, rows = primary
    dock = " + AutoEmpty Dock" if name[2] else ""
    if doc.get("name") != f"iRobot Roomba {name[1]} Combo Robot{dock} {code}":
        return "the wiki name does not agree with the robot and dock on the maker's page"

    if re.fullmatch(r"aliases\[\d+\]", field):
        alias = claim.get("v")
        peer = _article(claim.get("src"), alias, registry, lines_for)
        if not peer or alias == code or peer[0].groups()[:2] != name.groups()[:2] or peer[0][3] == name[3]:
            return "the two article names must differ only in colour"
        if any(variants.get(c) != peer[1].get(c) for c in (code, alias)):
            return "both variant lists must give both exact codes, names and URLs"
        if n != k or k != peer[2] or claim.get("quote") != peer[3][k]:
            return "quote the complete article line of the other colour"
        return None

    if claim.get("src") != sid or k != number or not 0 <= n < len(lines) or claim.get("quote") != lines[n]:
        return "quote a full line of this machine's own article"
    if field == "type_basis" and n == k - 2 and claim.get("v") == "Combo Roboter":
        return None
    if field not in _METRIC or lines.count("Details (metrisch)") != 1:
        return "unsupported field or ambiguous metric section"
    start = lines.index("Details (metrisch)")
    offset, pattern, unit = _METRIC[field]
    if start <= k or n != start + offset or any(dom_lint.context_violation(flags, allow_own=False) for _, flags in rows[start:n + 1]):
        return "the row is outside the robot's metric section"
    match = re.fullmatch(pattern, lines[n])
    if not match or match[1] != claim.get("v") or unit != claim.get("unit"):
        return "the robot metric label, value or unit differs"
    return None
