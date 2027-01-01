#!/usr/bin/env python3
"""Fetch a source document into the local (gitignored) cache and register it.

usage: tools/fetch.py SOURCE_ID URL TYPE "Title" [--publisher P] [--covers M1,M2]
Registers into data/sources/<brand>.yaml with sha256 + retrieved date. The PDF is NOT
committed or rehosted; the wiki links to the URL. When EVIDENCE_DIR is set, the bytes
are also stored at $EVIDENCE_DIR/by-sha256/<sha256>, and the registry entry is refused
unless that file is present and hashes to the sha256. Text is extracted with
pdftotext (-layout) so the validator can verify quotes.

The download goes through tools/crawl.py, so robots.txt, the opt-out list and the delay between
requests apply. A refusal (401/403/451, a challenge page, robots.txt) is final: nothing is
registered and the page is not tried again another way.
"""
import sys, os, re, hashlib, subprocess, datetime, argparse, yaml, fcntl, html as _html
from html.parser import HTMLParser
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources
import evidence
import crawl
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = os.path.join(sources.shard_dir(), ".lock")

def load():
    return sources.load_sources(include_auto=False)

def save(reg, allow_change=()):
    """Additive only (reports/data-sot.md): an existing entry may change only when it is named in allow_change
    (the --force refetch, which needs --i-know-this-overwrites-canonical-data)."""
    old = load()
    for k, v in old.items():
        if k not in reg: raise SystemExit(f"refused: would drop registered source {k}")
        if reg[k] != v and k not in allow_change: raise SystemExit(f"refused: would change registered source {k}")
    for k, v in reg.items():
        if k not in old or old[k] != v:
            evidence.require_evidence((v or {}).get("sha256") if isinstance(v, dict) else None)
            sources.upsert_entry(k, v, allow_change=k in allow_change)

def cache_paths(sid):
    return (os.path.join(ROOT, "cache", "pdf", sid + ".pdf"), os.path.join(ROOT, "cache", "txt", sid + ".txt"))

def download(url, dest):
    """Get url through the polite crawler. Raises crawl.HostBlocked / crawl.Disallowed, or RuntimeError unless HTTP 200."""
    meta, data = crawl.Crawler().get(url, fresh=True, accept="*/*")
    if meta["status"] != 200: raise RuntimeError(f"HTTP {meta['status']} for {url}")
    if data[:2] == b"\x1f\x8b":  # gzip body served without Content-Encoding handling (e.g. archive id_ copies)
        import gzip; data = gzip.decompress(data)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    open(dest, "wb").write(data)
    evidence.store_evidence(data)
    return data

def extract(pdf, txt):
    os.makedirs(os.path.dirname(txt), exist_ok=True)
    subprocess.run(["pdftotext", "-layout", pdf, txt], check=True)
    return os.path.getsize(txt)

class _Text(HTMLParser):
    """HTML -> text, one line per block; table cells joined with 4 spaces (like pdftotext columns)."""
    SKIP = {"script", "style", "noscript", "svg", "head"}
    BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "br", "section", "table", "ul", "ol", "dt", "dd"}
    def __init__(self): super().__init__(); self.out = []; self.skip = 0; self.line = ""; self.td = 0
    def handle_starttag(self, t, a):
        if t in self.SKIP: self.skip += 1
        elif t in ("td", "th"): self.line += "    "; self.td += 1
        elif t in self.BLOCK and not self.td: self.flush()
        elif self.td: self.line += " "
    def handle_endtag(self, t):
        if t in self.SKIP: self.skip = max(0, self.skip - 1)
        elif t in ("td", "th"): self.td = max(0, self.td - 1)
        elif t in self.BLOCK and not self.td: self.flush()
    def handle_data(self, d):
        if not self.skip: self.line += re.sub(r"\s+", " ", d)
    def flush(self):
        if self.line.strip(): self.out.append(self.line.strip())
        self.line = ""

def html_to_text(data, txt):
    p = _Text(); p.feed(data.decode("utf-8", "replace")); p.flush()
    os.makedirs(os.path.dirname(txt), exist_ok=True)
    with open(txt, "w") as out:
        out.write("\n".join(p.out) + "\n")
    return os.path.getsize(txt)

def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import sot
    if sot.flag_given(): os.environ["VW_SOT_ALLOW_WRITE"] = "1"  # consumed before argparse; checked by require_flag below
    ap = argparse.ArgumentParser()
    ap.add_argument("sid"); ap.add_argument("url"); ap.add_argument("type"); ap.add_argument("title")
    ap.add_argument("--publisher", default=None); ap.add_argument("--covers", default="")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    # registry source_type must be a schema enum value; map the short names people type to the enum
    alias = {"manual": "oem_manual", "parts_list": "oem_parts_list", "spec_sheet": "oem_spec_sheet",
             "product_page": "oem_web", "web": "oem_web", "recall": "government"}
    a.type = alias.get(a.type, a.type)
    import yaml as _y
    enum = _y.safe_load(open(os.path.join(os.path.dirname(__file__), "..", "schema", "wiki.schema.yaml")))["$defs"]["source"]["properties"]["source_type"]["enum"]
    if a.type not in enum:
        sys.exit(f"source_type {a.type!r} is not in the schema enum: {', '.join(enum)}")
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    _l = open(LOCK, "w"); fcntl.flock(_l, fcntl.LOCK_SH); exists = a.sid in load(); _l.close()
    if exists and not a.force:
        print("exists", a.sid); return
    if exists and a.force:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import sot
        sot.require_flag(f"fetch.py --force {a.sid} (replaces the registered hash/date that existing quotes rely on)")
    pdf, txt = cache_paths(a.sid)
    try:
        data = download(a.url, pdf)
    except (crawl.HostBlocked, crawl.Disallowed, RuntimeError) as e:
        sys.exit(f"refused, nothing registered: {e}")
    n = extract(pdf, txt) if data[:4] == b"%PDF" else html_to_text(data, txt)
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    lock = open(LOCK, "w"); fcntl.flock(lock, fcntl.LOCK_EX)
    reg = load()
    pages = None
    if data[:4] == b"%PDF":
        out = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout
        for line in out.splitlines():
            if line.startswith("Pages:"): pages = int(line.split()[1])
    reg[a.sid] = {
        "url": a.url, "title": a.title, "publisher": a.publisher, "source_type": a.type,
        "retrieved": datetime.date.today().isoformat(), "sha256": hashlib.sha256(data).hexdigest(),
        "pages": pages if data[:4] == b"%PDF" else 1, "text_extractable": n > 200,
        "covers_models": [c for c in a.covers.split(",") if c],
    }
    save(reg, allow_change=(a.sid,) if a.force else ())
    print(a.sid, len(data), "bytes", pages, "pages", "text" if n > 200 else "NO-TEXT(scanned)")

if __name__ == "__main__":
    main()
