"""Shared helpers: load cached source text and normalise for quote matching."""
import os, re, unicodedata, functools
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def norm(s, lower=True):
    s = unicodedata.normalize("NFKC", str(s))
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    s = re.sub(r"[\u2010-\u2015\u2212]", "-", s)
    s = s.replace("™", "").replace("®", "").replace("•", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s.lower() if lower else s

@functools.lru_cache(maxsize=None)
def pages(sid):
    p = os.path.join(ROOT, "cache", "txt", sid + ".txt")
    if not os.path.exists(p):
        return None
    raw = open(p, encoding="utf-8", errors="replace").read()
    return [norm(x) for x in raw.split("\f")]

@functools.lru_cache(maxsize=None)
def pages_cased(sid):
    p = os.path.join(ROOT, "cache", "txt", sid + ".txt")
    if not os.path.exists(p):
        return None
    raw = open(p, encoding="utf-8", errors="replace").read()
    return [norm(x, lower=False) for x in raw.split("\f")]

def find_exact(sid, quote):
    """Like find(), but letter case must match the source too (quotes are copied verbatim)."""
    ps = pages_cased(sid)
    if ps is None:
        return None
    q = norm(quote, lower=False)
    return [i + 1 for i, t in enumerate(ps) if q in t]

def find(sid, quote):
    """Return 1-based page numbers where the normalised quote occurs (None if no cache)."""
    ps = pages(sid)
    if ps is None:
        return None
    q = norm(quote)
    return [i + 1 for i, t in enumerate(ps) if q in t]

def value_in_quote(v, quote):
    q = norm(quote)
    if isinstance(v, bool):
        return True
    sv = norm(v)
    if sv in q:
        return True
    q2 = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", q)  # 1,200 watts states the value 1200
    if sv in q2:
        return True
    if re.fullmatch(r"0\.\d+", sv) and re.search(r"(?<![\d.])" + re.escape(sv[1:]) + r"(?!\d)", q):
        return True  # 0.7 is printed as ".7 Liters" (Dirt Devil spec tables)
    # numbers: allow 9.9 vs 9,9 and trailing .0
    if isinstance(v, (int, float)):
        alts = {str(v), str(v).replace(".", ","), ("%g" % v)}
        return any(a in q for a in alts)
    return False

@functools.lru_cache(maxsize=None)
def _raw_pages(sid):
    p = os.path.join(ROOT, "cache", "txt", sid + ".txt")
    if not os.path.exists(p):
        return None
    return [re.sub(r"\s+", " ", x).strip() for x in open(p, encoding="utf-8", errors="replace").read().split("\f")]

def verbatim(sid, quote, pg):
    """The source's own spelling of a quote on page pg (truth audit batch 5): find() lowercases, so a template
    heading like "Clearing Blockages" also matches a page that prints "Clearing blockages". Returns the quote
    as printed (first word-bounded occurrence), the quote itself when it is already verbatim, or None when the
    only matches start inside a word (e.g. "Pre-[filter cleaning] tool", "Re[filling the water tank]")."""
    ps = _raw_pages(sid)
    if ps is None or not (1 <= pg <= len(ps)):
        return quote
    t, q = ps[pg - 1], re.sub(r"\s+", " ", quote).strip()
    if re.search(r"(?<![\w-])" + re.escape(q), t):
        return q
    rx = re.compile(r"(?<![\w-])" + r"\s+".join(re.escape(w) for w in q.split()), re.I)
    m = rx.search(t)
    if m:
        return m.group(0)
    if re.search(r"\s+".join(re.escape(w) for w in q.split()), t, re.I):
        return None
    return quote  # differs only by normalisation (ligatures, ™, dashes): keep as is
