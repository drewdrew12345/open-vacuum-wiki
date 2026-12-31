#!/usr/bin/env python3
"""Print normalised sentences containing a year (for history quote picking). usage: years.py SID [regex] [max]"""
import sys, re, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from srctext import pages
sid = sys.argv[1]; rx = sys.argv[2] if len(sys.argv) > 2 else r"\b(18[5-9]\d|19\d\d|20[0-2]\d)\b"; mx = int(sys.argv[3]) if len(sys.argv) > 3 else 60
n = 0
for pi, t in enumerate(pages(sid) or [], 1):
    for s in re.split(r"(?<=[.!?])\s+(?=[a-z0-9\"(])|\s{2,}", t):
        if re.search(rx, s) and 25 < len(s) < 400:
            print(f"p{pi}: {s}"); n += 1
            if n >= mx: sys.exit()
