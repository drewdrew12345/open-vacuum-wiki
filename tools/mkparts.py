#!/usr/bin/env python3
"""Emit YAML part entries with verbatim quotes from a cached parts list.
usage: tools/mkparts.py SID category:PN[:name override] ...
Finds the line where PN appears as a token and quotes from PN to the end of the
description (two+ spaces delimit columns). Fails loudly if PN is not found."""
import sys, os, re, yaml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from srctext import ROOT
sid = sys.argv[1]
raw = open(os.path.join(ROOT, "cache", "txt", sid + ".txt"), errors="replace").read()
out = []
for spec in sys.argv[2:]:
    bits = spec.split(":", 2); cat, pn = bits[0], bits[1]; name = bits[2] if len(bits) > 2 else None
    hit = None
    for pi, page in enumerate(raw.split("\f"), 1):
        for line in page.splitlines():
            m = re.search(r"(?<![\w-])" + re.escape(pn) + r"(?![\w-])\s{1,}(.+?)(\s{3,}|$)", line)
            if m and re.search(r"[A-Za-z]{3}", m.group(1)):
                hit = (pi, pn + " " + re.sub(r"\s+", " ", m.group(1)).strip()); break
        if hit: break
    if not hit:
        sys.stderr.write(f"NOT FOUND {pn}\n"); continue
    pi, q = hit
    desc = q[len(pn):].strip()
    out.append({"name": name or desc, "category": cat,
                "part_number": {"v": pn, "src": sid, "loc": f"p.{pi}", "quote": q, "conf": "high"}})
print(yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=200))
