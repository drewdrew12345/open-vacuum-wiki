"""Parse a Miele US product data sheet (FS_*.pdf text) into verified claims."""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from srctext import ROOT
from author import C, Missing

LABELS = {
 "matnr": "Manufacturer material number", "ean": "EAN number", "line": "Product line", "ptype": "Product type", "motor": "Motor type",
 "color": "Color", "radius": "Operating radius in ft (m)", "cord": "Cord length in ft (m)", "bag": "FilterBag type",
 "bagvol": "FilterBag™ volume in qt (US) (l)", "exhaust": "Exhaust filter", "power": "Power", "db": "Volume in dB",
 "width": "Width in inches (mm)", "height": "Height in inches (mm)", "depth": "Depth in inches (mm)", "weight": "Weight in lbs (kg)",
 "wand": "Telescopic suction wand",
}
DESIG = re.compile(r"\b(S[A-Z]{2} (?:Parquet-3|\d{2,3}(?:-\d)?)|SF-[A-Z]{2} ?\d\d)\b")

def raw(sid): return open(os.path.join(ROOT, "cache", "txt", sid + ".txt"), errors="replace").read()

def parse(sid):
    t = raw(sid); first = t.split("\f")[0]
    out = {"_title": first.strip().splitlines()[0].strip()}
    for key, lab in LABELS.items():
        rx = re.compile(r"(?:^|\s{2,})" + re.escape(lab) + r"\s{2,}(\S.*?)(?=\s{2,}|$)", re.M)
        m = rx.search(t)
        if m:
            val = m.group(1).strip()
            out[key] = (val, f"{lab} {val}")
    acc = []; on = False
    for ln in t.splitlines():
        if "Standard accessories" in ln: on = True; continue
        if on:
            m = re.search(r"\s{2,}([A-Z][^•]+?)\s{2,}•\s*$", ln)
            if m: acc.append(re.sub(r"\s+", " ", m.group(1)).strip())
    out["_acc"] = list(dict.fromkeys(acc))
    return out

def claim(sid, d, key, v=None, unit=None, **k):
    if key not in d: return None
    val, q = d[key]
    try: return C(sid, q, val if v is None else v, unit, **k)
    except Missing as e:
        sys.stderr.write(f"warn {e}\n"); return None

def num(s):
    m = re.match(r"\s*(\d+(?:\.\d+)?)", s or ""); return m.group(1) if m else None

if __name__ == "__main__":
    import json
    for s in sys.argv[1:]: print(json.dumps(parse(s), ensure_ascii=False, indent=0)[:1500])
