"""How complete a page is: full, partial or stub.

The site works this out from the facts on the page each time it builds, so a page that gains specs or part numbers
stops being called a stub without anyone editing its `status`. tools/validate.py uses the same rule.
"""

def walk(o, path=""):
    """yield (path, node, kind) for claims and refs."""
    if isinstance(o, dict):
        if "src" in o and "quote" in o:
            yield path, o, ("claim" if "v" in o else "ref")
        for k, v in o.items():
            yield from walk(v, f"{path}.{k}" if path else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from walk(v, f"{path}[{i}]")


SPEC_MIN_FULL = 4

def count_nonnull(d):
    return sum(1 for v in (d or {}).values() if v)

def pn_count(items, allow_type_code=False):
    """orderable identifier present. For consumables an OEM bag/filter system code (e.g. Miele GN) counts."""
    return sum(1 for it in (items or []) if it.get("part_number") or (allow_type_code and it.get("type_code")))

def distinct_pns(items):
    """distinct orderable part numbers across parts + consumables (a bag listed in both counts once)"""
    return len({str((it.get("part_number") or {}).get("v")) for it in items if it.get("part_number")})

def compute_status(doc, fam):
    """full: ID + >=4 specs + consumable PN + >=3 distinct part numbers (parts + consumables) + issue + procedure + all verified.
    partial: >=5 verified facts. else stub (noindex)."""
    inh = doc.get("inherit_from_family") and fam
    def g(key):
        own = doc.get(key) or []
        return own + ((fam.get(key) or []) if inh else [])
    specs = dict((fam.get("specs") or {}) if inh else {}); specs.update({k: v for k, v in (doc.get("specs") or {}).items() if v})
    facts = sum(1 for _ in walk({k: v for k, v in doc.items()}) )
    facts += sum(1 for _ in walk(fam)) if inh else 0
    full = (count_nonnull(specs) >= SPEC_MIN_FULL and pn_count(g("consumables"), True) >= 1 and distinct_pns(g("parts") + g("consumables")) >= 3
            and len(g("issues")) >= 1 and len(g("maintenance")) >= 1)
    if full: return "full", facts
    if facts >= 5: return "partial", facts
    return "stub", facts

RANK = {"stub": 0, "partial": 1, "full": 2}

CONTENT = ("specs", "consumables", "parts", "issues", "maintenance")


def earned_status(doc, family=None):
    """The status to show. A page with nothing but its identity stays a stub however many facts identify it."""
    held = [doc] + ([family] if doc.get("inherit_from_family") and family else [])
    if not any(any(part.get(key).values()) if isinstance(part.get(key), dict) else part.get(key) for part in held for key in CONTENT):
        return "stub"
    return compute_status(doc, family or {})[0]
