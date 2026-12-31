"""print candidate fact lines from a cached source text (for hand-authoring thin-pass pages)."""
import sys, re, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sid = sys.argv[1]; maxp = int(sys.argv[2]) if len(sys.argv) > 2 else 999
t = open(os.path.join(ROOT, "cache", "txt", sid + ".txt"), errors="replace").read().split("\f")
for i, pg in enumerate(t[:maxp], 1):
    for ln in pg.splitlines():
        s = re.sub(r"\s+", " ", ln).strip()
        if not s or len(s) > 140: continue
        if re.search(r"(?i)part\s*(no|#|number)|\b\d{2,}V\b|volts?|watts?|\bamps?\b|\b\d+(\.\d+)?\s?(lbs?|ft|feet|kg|qt|gal)\b|troubleshoot|problem|model|hepa|belt|bag|filter", s) and re.search(r"[A-Z0-9]", s):
            print(f"p{i}: {s}")
