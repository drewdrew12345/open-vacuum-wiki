#!/usr/bin/env python3
"""List a Shopify-hosted manufacturer catalogue (via the store's public /products.json, through the
polite crawler) and fetch the HTML product page of each machine (not parts) for Tier B extraction.
  python3 tools/shopify_list.py hoover [--fetch]"""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from crawl import Crawler, HostBlocked, Disallowed, load_brands

MACHINE_TYPES = {
    "handheld vacuum": ("handheld", None), "steam mop": ("steam_mop", "steam_mop"), "robotic vacuum": ("robot", None), "wet/dry shop vacuum": ("wet_dry", "portable"),  # Shopify product_type -> (wiki type, subtype) ; anything else is not a machine page
    "upright": ("upright", None), "commercial vacuum": ("upright", "commercial"), "commercial": ("upright", "commercial"),
    "full size carpet cleaner": ("carpet_cleaner", "upright_extractor"), "compact carpet cleaner": ("carpet_cleaner", "upright_extractor"),
    "carpet cleaner": ("carpet_cleaner", "upright_extractor"), "commercial carpet cleaner": ("carpet_cleaner", "upright_extractor"),
    "spot cleaner": ("carpet_cleaner", "portable_spot"), "stick vac": ("stick", None), "stick vacuum": ("stick", None),
    "hand vacuum": ("handheld", None), "hard floor cleaners": ("wet_clean", "wet_dry_hard_floor"), "scrubber": ("wet_clean", "wet_dry_hard_floor"),
    "steam cleaner": ("steam_mop", None), "steam": ("steam_mop", None), "wet/dry vacuum": ("wet_dry", None), "canister": ("canister", None),
    "smart vacuum": ("robot", None), "orbiter": ("floor_scrubber", None),
}

import re
TITLE_TYPES = [(r"robot", "robotic vacuum"), (r"wet[ /-]?dry|rapidwash|floorshine|floormop", "hard floor cleaners"), (r"spotclean|spot clean", "spot cleaner"),
               (r"canister|mighty mite|whirlwind", "canister"), (r"handheld", "handheld vacuum"), (r"stick|3-in-1|2-in-1|blaze|reacti|stylus|lightspeed|rapidclean", "stick vacuum"),
               (r"upright|powerspeed|maxswivel|max swivel|flexreach|omniverse|dashsprint|airspeed|air speed|innova", "upright")]

TITLE_GENERIC = {"stick vacuum": r"stick", "upright": r"upright", "canister": r"canister", "hard floor cleaners": r"wet[ /&-]*(?:and )?dry"}

def infer_type(p, cfg, want_match=False):
    """cfg title_types (robot/enthusiast stores whose product_type lumps machines together): type keyword from the title,
    for products whose product_type is one of cfg machine_product_types; refurbished, bundles and sets are skipped."""
    if cfg.get("title_types"):
        if (p.get("product_type") or "").strip().lower() not in [x.lower() for x in cfg.get("machine_product_types") or []]: return None
        if re.search(r"refurbish|bundle|\bset\b|\bkit\b|trade-?in|warranty|accessor|\s\+\s|live only|membership|app only|flash sale|% off|\bfree\b|\bsale\b|anniversary", p["title"], re.I): return None
        for pat, t in cfg["title_types"]:
            m = re.search(pat, p["title"], re.I)
            if m: return (t, m.group(0)) if want_match else t
        return None
    return _infer_type_empty(p, cfg, want_match)

def _infer_type_empty(p, cfg, want_match=False):
    """For stores that leave Shopify product_type empty (Eureka): the type keyword read from the product title, for machine SKUs only."""
    if (p.get("product_type") or "").strip() or not cfg.get("machine_sku"): return None
    skus = [v.get("sku") or "" for v in p.get("variants") or []]
    if not any(re.match(cfg["machine_sku"], s or "") for s in skus): return None
    if re.search(r"accessor|kit\b|replacement|charger|battery|solution|formula", p["title"], re.I): return None
    if re.search(r"filter|bags?\b|belt|brush\b|tool\b|mop pads?", p["title"], re.I) and not re.search(r"vacuum|cleaner", p["title"], re.I): return None
    for pat, t in TITLE_TYPES:
        m = re.search(pat, p["title"], re.I)
        if m:
            # truth audit batch 5: quote the generic type word when the title has one ("ReactiSense ... Cordless Stick Vacuum"
            # -> "Stick", not the line name "Reacti"); a title naming only the product line keeps the line keyword (flagged)
            g = re.search(TITLE_GENERIC.get(t, r"(?!x)x"), p["title"], re.I)
            return (t, (g or m).group(0)) if want_match else t
    return None

def catalogue(cr, base):
    allp = []
    for page in range(1, 20):
        m, b = cr.get(f"{base}/products.json?limit=250&page={page}", accept="application/json")
        if m["status"] != 200: break
        ps = json.loads(b)["products"]; allp += ps
        if len(ps) < 250: break
    return allp, f"{base}/products.json?limit=250&page=1"

def machines(cr, brand):
    cfg = load_brands()[brand]; base = cfg["shopify"]
    prods, url = catalogue(cr, base)
    return [p for p in prods if (p.get("product_type") or "").strip().lower() in MACHINE_TYPES or infer_type(p, cfg)], prods, base

if __name__ == "__main__":
    cr = Crawler(); brand = sys.argv[1]
    ms, allp, base = machines(cr, brand)
    print(f"{brand}: {len(allp)} products, {len(ms)} machine pages", file=sys.stderr)
    for p in ms:
        url = f"{base}/products/{p['handle']}"
        if "--fetch" in sys.argv:
            try:
                meta, body = cr.get(url); print(meta["status"], len(body), url, flush=True)
            except HostBlocked as e: print("BLOCKED", e, flush=True); break
            except Disallowed: print("DISALLOWED", url, flush=True)
        else: print(p.get("product_type"), url)
