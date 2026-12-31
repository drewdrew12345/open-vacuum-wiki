"""Clean-room lint (reports/copyright.md rec. 3): flag prose fields that copy a run of >= N words verbatim
from a cached source the page cites. Quotes (`quote:`) are exempt; they are the verification evidence and
are capped separately (QUOTE_WARN / QUOTE_FAIL words).

Prose fields are the wiki's own text: summaries, descriptions, notes, steps, fixes, symptoms, causes, titles."""
import os, re, hashlib, html as _H
from urllib.parse import urlsplit
from srctext import norm, ROOT

RUN = 12
QUOTE_WARN, QUOTE_FAIL = 25, 40
PROSE_KEYS = {"steps", "summary", "description", "notes", "note", "fix", "symptom", "cause", "title", "gaps", "todo", "caption", "alt"}
_TOK = re.compile(r"[a-z0-9]+(?:['.][a-z0-9]+)*")

def toks(s): return _TOK.findall(norm(s))

_GR = {}
def grams(sid, reg):
    """set of RUN-word shingles (hashed) of a source's cached text, or None when not cached here"""
    if sid in _GR: return _GR[sid]
    t = None
    fp = os.path.join(ROOT, "cache", "txt", sid + ".txt")
    if os.path.exists(fp): t = open(fp, encoding="utf-8", errors="replace").read()
    else:
        url = (reg.get(sid) or {}).get("url", "")
        cp = os.path.join(ROOT, "cache", "crawl", urlsplit(url).netloc, hashlib.sha1(url.encode()).hexdigest() + ".body") if url else ""
        if cp and os.path.exists(cp): t = re.sub(r"<[^>]+>", " ", _H.unescape(open(cp, "rb").read().decode("utf-8", "replace")))
    if t is None: _GR[sid] = None; return None
    w = toks(t)
    _GR[sid] = {hash(tuple(w[i:i + RUN])) for i in range(len(w) - RUN + 1)}
    return _GR[sid]

def prose(o, key=""):
    """yield (path, text) for the wiki's own prose strings (not quotes)"""
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "quote": continue
            yield from ((f"{k}" + (f".{p}" if p else ""), t) for p, t in prose(v, k))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from ((f"[{i}]" + (f".{p}" if p else ""), t) for p, t in prose(v, key))
    elif isinstance(o, str) and key in PROSE_KEYS and len(o.split()) >= RUN:
        yield "", o

def cited(o, out=None):
    out = set() if out is None else out
    if isinstance(o, dict):
        if isinstance(o.get("src"), str): out.add(o["src"])
        for v in o.values(): cited(v, out)
    elif isinstance(o, list):
        for v in o: cited(v, out)
    return out

def copied_runs(doc, reg):
    """list of (path, longest copied run text) for prose that repeats >= RUN words of a cited source"""
    srcs = {s for s in set(doc.get("sources") or []) | cited(doc) if s in reg}  # reg passed in decides which sources count (US government works are exempt, 17 USC 105)
    gs = [g for g in (grams(s, reg) for s in sorted(srcs)) if g]
    if not gs: return []
    hits = []
    for path, text in prose(doc):
        w = toks(text)
        flags = [i for i in range(len(w) - RUN + 1) if any(hash(tuple(w[i:i + RUN])) in g for g in gs)]
        if flags:
            i = flags[0]; j = i
            while j + 1 in flags: j += 1
            hits.append((path, " ".join(w[i:j + RUN])))
    return hits
