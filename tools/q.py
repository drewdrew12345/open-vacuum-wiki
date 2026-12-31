#!/usr/bin/env python3
"""Grep a cached source by regex, printing page:line. usage: tools/q.py SID REGEX [-C n]"""
import sys, os, re
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sid, rx = sys.argv[1], sys.argv[2]
ctx = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[3] == "-C" else 0
raw = open(os.path.join(ROOT, "cache", "txt", sid + ".txt"), errors="replace").read()
for pi, page in enumerate(raw.split("\f"), 1):
    lines = page.splitlines()
    for li, l in enumerate(lines):
        if re.search(rx, l, re.I):
            for k in range(max(0, li - ctx), min(len(lines), li + ctx + 1)):
                print(f"p{pi}:{k+1}: {lines[k].rstrip()}")
            if ctx: print("--")
