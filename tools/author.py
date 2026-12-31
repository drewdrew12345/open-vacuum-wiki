"""Authoring helpers. Every helper verifies the quote against the cached source
at write time and records the page, so nothing unverifiable reaches data/."""
import os, re, sys, yaml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from srctext import find, value_in_quote, verbatim, ROOT

class Missing(Exception): pass

def _loc(sid, quote):
    pg = find(sid, quote)
    if not pg:
        raise Missing(f"[{sid}] quote not found: {quote!r}")
    return f"p.{pg[0]}"

def C(sid, quote, v=None, unit=None, conf="high", derived=None, note=None):
    """Claim. If v is None, v is the quote itself."""
    v = quote if v is None else v
    if not derived and not value_in_quote(v, quote):
        raise Missing(f"[{sid}] value {v!r} not in quote {quote!r}")
    d = {"v": v}
    if unit: d["unit"] = unit
    d.update(src=sid, loc=_loc(sid, quote), quote=quote, conf=conf)
    if derived: d["derived"] = derived
    if note: d["note"] = note
    return d

def R(sid, quote):
    loc = _loc(sid, quote)  # find() is case-insensitive: store the source's own spelling (truth audit batch 5)
    return {"src": sid, "loc": loc, "quote": verbatim(sid, quote, int(loc[2:])) or quote}

def tryC(*a, **k):
    """Claim or None (prints a warning) - for bulk extraction."""
    try:
        return C(*a, **k)
    except Missing as e:
        sys.stderr.write(f"warn: {e}\n"); return None

def P(sid, cat, pn, name=None, notes=None):
    """Part entry from a parts list: quote = 'PN description' from the same line."""
    raw = open(os.path.join(ROOT, "cache", "txt", sid + ".txt"), errors="replace").read()
    for line in raw.splitlines():
        m = re.search(r"(?<![\w-])" + re.escape(pn) + r"(?![\w-])\s+(.+?)(\s{3,}|$)", line)
        if m and re.search(r"[A-Za-z]{3}", m.group(1)):
            q = pn + " " + re.sub(r"\s+", " ", m.group(1)).strip()
            d = {"name": name or re.sub(r"\s+", " ", m.group(1)).strip().replace("™", ""), "category": cat,
                 "part_number": C(sid, q, pn)}
            if notes: d["notes"] = notes
            return d
    raise Missing(f"[{sid}] part {pn} not found")

def PQ(sid, cat, pn, quote, name, notes=None):
    """Part entry with an explicit quote (for manuals where PN and name are not on one line)."""
    d = {"name": name, "category": cat, "part_number": C(sid, quote, pn)}
    if notes: d["notes"] = notes
    return d

def dump(doc, relpath):
    import sot
    if not sot._state["active"]:  # reports/data-sot.md: only archived generators (which call sot.guard()) may use dump()
        raise SystemExit(f"refused: author.dump({relpath!r}) writes canonical data; edit data/{relpath} directly "
                         "(archived generators call tools/sot.py guard() first)")
    p = os.path.join(ROOT, "data", relpath)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    # Keep a type_basis that was added to the YAML after generation (reports/truth-audit.md, review r2) when the
    # generator itself does not produce one, so a rerun does not silently drop the quoted machine type.
    if isinstance(doc, dict) and doc.get("kind") == "model" and "type_basis" not in doc and os.path.exists(p):
        old = yaml.safe_load(open(p)) or {}
        tb = old.get("type_basis")
        if tb and tb.get("src") in (doc.get("sources") or []) and old.get("type") == doc.get("type"):
            at = "subtype" if "subtype" in doc else "type"
            doc = {k2: v2 for kv in [((k, v),) + ((("type_basis", tb),) if k == at else ()) for k, v in doc.items()] for k2, v2 in kv}
    with open(p, "w") as f:
        yaml.safe_dump(doc, f, sort_keys=False, allow_unicode=True, width=180)
    return p

def Rany(sid, *quotes):
    """First quote that is found in the source (for layout variations)."""
    for q in quotes:
        if find(sid, q):
            return R(sid, q)
    raise Missing(f"[{sid}] none of {quotes!r}")

def Cany(sid, cands, unit=None, conf="high", note=None):
    """cands: list of (quote, value). First that verifies wins; None if none."""
    for q, v in cands:
        try:
            return C(sid, q, v, unit, conf, note=note)
        except Missing:
            pass
    sys.stderr.write(f"warn: [{sid}] no candidate verified: {cands[0]}\n")
    return None

def tryP(sid, cat, pn, name=None, notes=None):
    try:
        return P(sid, cat, pn, name, notes)
    except Missing as e:
        sys.stderr.write(f"warn: {e}\n"); return None
