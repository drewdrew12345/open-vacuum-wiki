#!/usr/bin/env python3
"""ctx.py SID kw1 [kw2...] : print normalised context around keywords (all occurrences up to 3)"""
import sys, os, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from srctext import pages
sid=sys.argv[1]
ps=pages(sid) or []
for k in sys.argv[2:]:
    n=0
    for pi,t in enumerate(ps,1):
        for m in re.finditer(re.escape(k.lower()), t):
            print(f"[{sid} p{pi}] {k}: ...{t[max(0,m.start()-150):m.start()+250]}..."); n+=1
            if n>=3: break
        if n>=3: break
    if n==0: print(f"[{sid}] {k}: NOT FOUND")
