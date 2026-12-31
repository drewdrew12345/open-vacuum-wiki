#!/usr/bin/env python3
"""Tier B extractors: manufacturer product page (cached by tools/crawl.py) -> structured record.

Only label/value facts are taken: JSON-LD Product identity, spec-table label/value pairs, the
manufacturer's own category / product_type, and accessory part numbers the page lists.
Descriptions, marketing copy and images are never copied.
"""
import re, json, html as H

def clean(s):
    s = H.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    s = s.replace("\u00ae", "").replace("\u2122", "").replace("\u00a0", " ")
    return " ".join(s.split())

def jsonld(htm):
    out = []
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', htm, re.S | re.I):
        try: d = json.loads(m.group(1).strip())
        except Exception:
            try: d = json.loads(m.group(1).strip(), strict=False)  # raw control characters inside strings (eufy)
            except Exception: continue
        stack = d if isinstance(d, list) else [d]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if "@graph" in x: stack += x["@graph"] if isinstance(x["@graph"], list) else [x["@graph"]]
                out.append(x)
            elif isinstance(x, list): stack += x
    return out

def jsonld_product(htm):
    for x in jsonld(htm):
        t = x.get("@type"); t = t if isinstance(t, list) else [t]
        if "Product" in t or "ProductGroup" in t: return x
    return None

# ---------------------------------------------------------------- Shark (Salesforce Commerce Cloud)
def sfcc_shark(htm, url):
    pairs = [(lab(l), clean(v), "spec_table") for l, v in re.findall(
        r'pd-attribute-label">([^<]*)</span>\s*<span class="pd-attribute-value">(.*?)</span>', htm, re.S)]
    u = H.unescape(htm)
    m = re.search(r'"event":"view_item","ecommerce":\{.*?"items":\[\{(.*?)\}\]', u, re.S)
    item = {}
    if m:
        for k in ("item_id", "item_name", "item_category", "item_category2", "full_category"):
            mm = re.search(r'"%s":"([^"]*)"' % k, m.group(1))
            if mm: item[k] = mm.group(1)
    acc = []
    lm = re.search(r'"item_list_name":"Add-ons & Accessories","currency":"USD","items":\[(.*?)\]\}', u, re.S)
    if lm:
        for pid, nm in re.findall(r'"item_id":"([^"]+)","item_name":"([^"]+)"', lm.group(1)):
            if (pid, nm) not in acc: acc.append((pid, clean(nm)))
    ld = jsonld_product(htm) or {}
    sku = ld.get("mpn") or ld.get("sku") or item.get("item_id")
    return {"sku": sku, "skus": [sku] if sku else [], "name": clean(ld.get("name") or item.get("item_name") or ""),
            "category": item.get("item_category"), "category_quote": f'item_category: {item.get("item_category")}' if item.get("item_category") else None,
            "category_method": "data_layer", "full_category": item.get("full_category"), "pairs": pairs, "accessories": acc,
            "accessory_list": "Add-ons & Accessories", "jsonld": {k: ld.get(k) for k in ("productID", "mpn", "sku", "name") if ld.get(k)}}

SHARK_TYPES = {"upright vacuums": ("upright", None), "cordless stick vacuums": ("stick", None), "corded stick vacuums": ("stick", None),
               "stick vacuums": ("stick", None), "handheld vacuums": ("handheld", None), "robot vacuums": ("robot", None),
               "robot vacuum & mops": ("robot", "robot_vacuum_mop"), "steam mops": ("steam_mop", "steam_mop"), "steam mops & scrubbers": ("steam_mop", "steam_mop"),
               "carpet cleaners": ("carpet_cleaner", None), "carpet & upholstery cleaners": ("carpet_cleaner", None),
               "wet dry vacuums": ("wet_clean", "wet_dry_hard_floor"), "wet & dry vacuums": ("wet_clean", "wet_dry_hard_floor"),
               "hard floor cleaners": ("wet_clean", "wet_dry_hard_floor"), "vacuum mops": ("wet_clean", "wet_dry_hard_floor"),
               "canister vacuums": ("canister", None), "portable carpet & upholstery cleaners": ("carpet_cleaner", "portable_spot")}

# ---------------------------------------------------------------- TTI Shopify stores (Hoover, Dirt Devil, Oreck)
def shopify_tti(htm, url, product=None):
    pairs = []
    for it in re.findall(r'<li class="product-details-tabs__spec-item[^"]*"[^>]*>(.*?)</li>', htm, re.S):
        k = re.search(r'spec-key[^>]*>(.*?)</span>', it, re.S); v = re.search(r'spec-value[^>]*>(.*?)</span>', it, re.S)
        if k and v: pairs.append((lab(k.group(1)), clean(v.group(1)), "spec_table"))
    if not pairs:  # Dirt Devil theme: <span class="label">..</span> <span class="value">..</span>
        for k, v in re.findall(r'<span class="label">([^<]{2,60})</span>\s*<span class="value">(.*?)</span>', htm, re.S):
            pr = (lab(k), clean(v), "spec_table")
            if pr not in pairs and len(pr[1]) < 160: pairs.append(pr)
    if not pairs:  # BLACK+DECKER theme: <span>Label:</span></div><div>Value</div>
        for k, v in re.findall(r'<span>([^<]{2,60}):</span>\s*</div>\s*<div>([^<]{1,160})</div>', htm):
            pr = (lab(k), clean(v), "spec_table")
            if pr not in pairs: pairs.append(pr)
    if not pairs:  # Eureka theme: productParametersBox_title / productParametersBox_text
        for k, v in re.findall(r'productParametersBox_title">(.*?)</h3>\s*<div class="productParametersBox_text">(.*?)</div>', htm, re.S):
            pr = (lab(k), clean(v), "spec_table")
            if pr[0] and pr[1] and pr not in pairs and len(pr[1]) < 160: pairs.append(pr)
    if not pairs:  # Dreame theme: specifications__label / specifications__value
        for k, v in re.findall(r'class="specifications__label">(.*?)</div>\s*<div class="specifications__value">(.*?)</div>', htm, re.S):
            pr = (lab(k), clean(v), "spec_table")
            if pr[0] and pr[1] and pr not in pairs and len(pr[1]) < 160: pairs.append(pr)
    if not pairs:  # Roborock theme: product-specifications section, <span class="font-semibold ...">Label: </span>value</h3>
        i = htm.find('class="shopify-section product-specifications"')
        if i >= 0:
            for k, v in re.findall(r'<span class="font-semibold[^"]*">\s*([^<]{2,80}?):?\s*</span>([^<]{1,160})</h3>', htm[i:i + 200000]):
                pr = (lab(k), clean(v), "spec_table")
                if pr[0] and pr[1] and pr not in pairs: pairs.append(pr)
    if not pairs:  # Dreame theme (2): <div class="common-title"><small>Specifications</small></div> ... <li><span>Label</span><span>Value</span></li>
        i = htm.find("<small>Specifications</small>"); end = "</ul>"
        if i < 0: i = htm.find('class="common-spec-content"'); end = "</section>"
        if i >= 0:
            j = htm.find(end, i)
            for k, v in re.findall(r"<li>\s*<span>\s*([^<]{2,80}?)\s*</span>\s*<span>\s*([^<]{1,160}?)\s*</span>\s*</li>", htm[i:j if j > 0 else i + 50000]):
                pr = (lab(k), clean(v), "spec_table")
                if pr[0] and pr[1] and pr not in pairs: pairs.append(pr)
    if not pairs:  # Narwal theme: <span class="p2 bold-600">Label</span> <p class="p2 c-grey">Value</p>
        for k, v in re.findall(r'<span class="p2 bold-600">\s*([^<]{2,80}?)\s*</span>\s*<p class="p2 c-grey">\s*([^<]{1,160}?)\s*</p>', htm):
            pr = (lab(k), clean(v), "spec_table")
            if pr[0] and pr[1] and pr not in pairs: pairs.append(pr)
    if not pairs:
        pairs = generic_pairs(htm)
    p = product or {}
    skus = [v.get("sku").strip() for v in p.get("variants") or [] if (v.get("sku") or "").strip()]
    return {"sku": skus[0] if skus else None, "skus": list(dict.fromkeys(skus)), "name": clean(p.get("title") or ""),
            "category": p.get("product_type"), "category_quote": f'product_type: {p.get("product_type")}' if p.get("product_type") else None,
            "category_method": "shopify_json", "pairs": pairs, "accessories": [], "tags": p.get("tags"),
            "variants": [{"sku": (v.get("sku") or "").strip(), "title": v.get("title"), "barcode": v.get("barcode")} for v in p.get("variants") or []]}

# ---------------------------------------------------------------- generic (tables / dl / labelled spans)
def generic_pairs(htm):
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return []
    soup = BeautifulSoup(htm, "html.parser"); out = []
    for tr in soup.select("table tr"):
        cells = tr.find_all(["th", "td"])
        if len(cells) == 2:
            l, v = lab(cells[0].get_text(" ")), clean(cells[1].get_text(" "))
            if 1 < len(l) < 60 and 0 < len(v) < 160: out.append((l, v, "spec_table"))
    for dl in soup.find_all("dl"):
        for dt in dl.find_all("dt"):
            dd = dt.find_next_sibling("dd")
            if dd:
                l, v = lab(dt.get_text(" ")), clean(dd.get_text(" "))
                if 1 < len(l) < 60 and 0 < len(v) < 160: out.append((l, v, "spec_table"))
    return out

# ---------------------------------------------------------------- labelled spec rows (div/span themes, e.g. Dreame 2025-26)
# Each pair is (row container, label element class, value element class). Only rows whose label and value are siblings
# inside one row are read; accessory blurbs ("<li>Weight: 72 g</li>") and side-by-side comparison grids are not matched.
LABELLED_ROWS = [("cfg-spec__row", "cfg-spec__col-label", "cfg-spec__col-value"),
                 ("spec-item", "spec-label", "spec-value"), ("spec-item", "spec-title", "spec-value"),
                 ("spec-item", "spec-name", "spec-value"), ("p-spec-item", "p-spec-name", "p-spec-value"),
                 ("pdp-table-item", "pdp-table-col-1", "pdp-table-col-2")]
SPEC_HEADING = re.compile(r"^\s*(?:technical\s+)?specifications?\s*$", re.I)


def labelled_pairs(htm):
    """label/value rows from class-labelled spec lists, and <li><span|div>Label</..><span|div>Value</..></li> rows that sit
    in a block headed exactly "Specifications". Labels with non-English letters (a stray translated row) are dropped."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return []
    soup = BeautifulSoup(htm, "html.parser"); out = []
    def add(l, v):
        l, v = lab(l), clean(v)
        if not (1 < len(l) < 80 and 0 < len(v) < 160) or re.search(r"[^\x00-\x7f\u00b0\u00d7\u2013\u2122\u00ae\u2103\u2109]", l): return
        if (l, v, "spec_table") not in out: out.append((l, v, "spec_table"))
    for row_c, lab_c, val_c in LABELLED_ROWS:
        for row in soup.find_all(class_=row_c):
            le, ve = row.find(class_=lab_c), row.find(class_=val_c)
            if le and ve: add(le.get_text(" "), ve.get_text(" "))
    if out: return out
    for h in soup.find_all(string=SPEC_HEADING):
        box = h.parent
        for _ in range(4):  # the nearest ancestor that holds the rows
            if box is None or box.find("li"): break
            box = box.parent
        if box is None: continue
        for li in box.find_all("li"):
            kids = [k for k in li.find_all(["span", "div"], recursive=False)]
            if len(kids) == 2 and not kids[0].find(["span", "div"]) and not kids[1].find(["span", "div"]):
                add(kids[0].get_text(" "), kids[1].get_text(" "))
        if out: return out
    return out


# ---------------------------------------------------------------- normalisation to wiki spec keys
NUM = r"(\d+(?:[.,]\d+)?)"
def _num(v):
    # a bare leading-dot decimal (Dirt Devil "Dirt Cup Capacity: .7 Liters") is read as 0.7, not 7 (truth audit batch 3)
    m = re.search(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?|(?<![\w.])\.\d+", v)
    if not m: return None
    t = m.group(0)
    if t.startswith("."): return "0" + t
    return t.replace(",", "") if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", t) else t.replace(",", ".")

def _ld_id(ld, keys):
    """(value, quote) from the first JSON-LD key in keys that is set; the quote names the key the value came from."""
    for k in keys:
        v = str(ld.get(k) or "").strip()
        if v: return v, f"{k}: {v}"
    return None, None

def lab(s): return clean(s).rstrip(":").strip()

CAP_UNITS = [(r"fl\.?\s*oz|ounces?|\boz\b", "oz"), (r"\bml\b|millilit", "ml"), (r"\bl\b|lit(er|re)s?", "L"), (r"gal(lon)?s?", "gal"), (r"qt|quarts?", "qt"), (r"cups?", "cups")]
def cap_unit(v):
    """'12.8 Ounces' -> ('12.8', 'oz'); None when the unit is not stated or ambiguous"""
    n = _num(v)
    if not n: return None
    rest = v.lower()[v.lower().find(n.split(".")[0]) + len(n):][:20] if n.split(".")[0] in v else v.lower()
    for pat, u in CAP_UNITS:
        if re.search(pat, rest): return n, u
    return None

def map_pair(label, value, wtype):
    """-> (key, v, unit, derived|None) or ('part', kind, pn) or None (listed only).
    A numeric value of 0 (e.g. "Cord Length: 0 in" on a cordless page) is placeholder data, not a spec: it stays a listed attribute."""
    r = _map_pair(label, value, wtype)
    if r and r[0] != "part" and r[2] is not None:
        try:
            if float(str(r[1])) == 0: return None
        except ValueError: pass
    return r

def _map_pair(label, value, wtype):
    l = label.lower().strip(" :"); v = value.strip(); n = _num(v)
    lv = v.lower()
    if re.search(r"part ?#|part number|replacement .*(filter|belt|bag)", l):
        pn = v if re.fullmatch(r"[A-Z0-9][A-Z0-9\-]{3,15}", v) else None
        if pn:
            kind = "filter" if "filter" in l else "belt" if "belt" in l else "bag" if "bag" in l else "part"
            return ("part", kind, pn)
        return None
    if l in ("weight", "product weight", "unit weight", "net weight", "net weight (w/o accys)", "net weight (with accys)", "vacuum body weight", "net weight: robot", "robot weight", "robot vacuum weight", "robot weight (lb)", "robot weight (lbs)", "main unit weight", "weight (lb)", "weight (lbs)", "item weight", "weight (lbs)", "weight (lbs.)", "item weight", "product weight (lbs)") and n:
        if re.search(r"(?<![a-z])kg\b", lv) and not re.search(r"(?<![a-z])lbs?\b", lv.split("kg")[0]): return ("weight_kg", n, "kg", None)
        if re.search(r"(?<![a-z])lbs?\b|pounds?", lv) or "lb" in l: return ("weight_lb", n, "lb", None)
    if l in ("cord length", "power cord length", "cord length (ft)", "power cord") and n:
        if re.search(r"\bft\b|feet|'", lv) or "ft" in l: return ("cord_length_ft", n, "ft", None)
        if re.fullmatch(r"\d+(?:[.,]\d+)?\s*m", lv):
            ft = float(n) * 3.28084
            return ("cord_length_ft", f"{ft:.1f}", "ft", f"converted from {n} m")
        if re.search(r"\bin\b|inch", lv):
            ft = float(n) / 12
            return ("cord_length_ft", f"{ft:g}" if ft == int(ft) else f"{ft:.1f}", "ft", f"converted from {n} in")
    if l in ("cleaning path", "cleaning path width", "cleaning width", "nozzle width", "cleaning path (in)") and n and re.search(r"\bin\b|inch|\"", lv + " " + l):
        return ("cleaning_width_in", n, "in", None)
    if l in ("product dimensions", "dimensions", "assembled dimensions", "product dimensions (l x w x h)", "product (w x h x d)", "robot vacuum dimensions", "robot dimensions", "robot (w × d × h)", "robot dimensions (in)"):
        return ("dimensions", v, None, None)
    if l in ("reach", "cleaning reach", "operating radius") and n and re.search(r"\bft\b|feet", lv):
        return ("operating_radius_ft", n, "ft", None)
    if l in ("amperage", "motor amps", "amps", "amperage (a)", "current") and n:
        return ("motor_current_a", n, "A", None)
    if l in ("wattage", "motor watts", "watts", "power", "rated power", "input power") and n and re.search(r"\bw\b|watt", lv + " " + l):
        return ("motor_power_w", n, "W", None)
    if l in ("voltage", "volts", "rated voltage", "motor volts") and n and wtype not in ("stick", "handheld", "robot"):
        return ("voltage_v", n, "V", None)
    if l in ("dust cup capacity", "dirt cup capacity", "dust bin capacity", "dust box capacity", "bin capacity", "dirt bin capacity", "dust cup capacity (dry)", "dustbin capacity", "dust tank capacity") and n:
        unit = "ml" if re.search(r"\bml\b", lv) else "L" if re.search(r"lit|\bl\b", lv) else "qt" if re.search(r"\bqt|quart", lv) else "oz" if re.search(r"\boz|ounce", lv) else None
        if unit: return ("bin_capacity" if wtype == "robot" else "dust_cup_capacity", n, unit, None)
    if l in ("bag capacity",) and n:
        cu = cap_unit(v)
        return ("bag_capacity", cu[0], cu[1], None) if cu else None
    if l in ("filter type", "filtration", "filtration type", "filter", "secondary filtration") and not re.fullmatch(r"[A-Z0-9\-]{4,15}", v) and len(v) < 80 and v.strip().lower() not in ("n/a", "na", "-", "none"):
        return ("filtration", v, None, None)
    if l in ("run time", "runtime", "battery run time", "max run time", "maximum runtime", "max runtime", "maximum run time", "run time (minutes)", "battery runtime", "battery life") and n and re.search(r"min", lv + " " + l):
        return ("runtime_min", n, "min", None)
    if l in ("charge time", "charging time", "battery charge time", "recharge time") and n and re.search(r"hour|hr|\bh\b", lv + " " + l):
        if "%" in lv:  # "80% = 1 Hour / 100% = 2 Hour": take the time to a full charge, never the percentage
            m = re.search(r"100\s*%\s*=\s*(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b", lv)
            return ("charge_time_h", m.group(1), "h", None) if m else None
        return ("charge_time_h", n, "h", None)
    if l in ("battery", "battery type", "battery voltage", "battery system", "battery volts", "battery capacity", "battery capacity (mah)") and len(v) < 60:
        return ("battery", v, None, None)
    if l == "container capacity (gal)" and n and wtype == "wet_dry":
        return ("tank_capacity_gal", n, "gal", None)
    tanky = wtype in ("carpet_cleaner", "wet_clean", "steam_mop")
    if tanky and n and re.search(r"(clean|fresh|solution|formula).*(tank|capacity)", l) and not re.search(r"dirt|recovery", l):
        cu = cap_unit(v)
        return ("clean_tank_capacity", cu[0], cu[1], None) if cu else None
    if tanky and n and re.search(r"(dirty|recovery|dirt).*(tank|capacity)", l):
        cu = cap_unit(v)
        return ("dirty_tank_capacity", cu[0], cu[1], None) if cu else None
    if wtype == "steam_mop" and n and re.search(r"water tank", l):
        cu = cap_unit(v)
        return ("water_tank_capacity", cu[0], cu[1], None) if cu else None
    if wtype == "robot" and n and re.search(r"suction", l) and re.search(r"(?<![a-z])pa\b", lv):
        return ("suction_pa", n, "Pa", None)
    if n and re.search(r"noise|sound", l) and re.search(r"db", lv):
        return ("sound_dba", n, "dB(A)" if re.search(r"db\s*\(?a", lv) else "dB", None)
    return None

SKIP_LISTED = re.compile(r"description|feature|benefit|why |overview|highlight|price|msrp|review|rating|award|what.?s in|in the box|warning|prop ?65|^shopping$|points", re.I)

# ---------------------------------------------------------------- LG (spec table data embedded as JSON: allInfo[].tableData[])
def _crumbs(htm):
    for x in jsonld(htm):
        if x.get("@type") == "BreadcrumbList":
            return [clean(str(i.get("name") or "")) for i in sorted(x.get("itemListElement") or [], key=lambda i: int(i.get("position") or 0))]
    return []

def lg_json(htm, url):
    pairs = []
    i = htm.find('"allInfo":')
    if i > 0:
        try:
            groups, _ = json.JSONDecoder().raw_decode(htm[i + len('"allInfo":'):])
        except Exception:
            groups = []
        for g in groups or []:
            sub = g.get("subtitle") or ""
            for row in g.get("tableData") or []:
                l, v = lab(row.get("term") or ""), clean(row.get("description") or "")
                if not l or not v: continue
                if "warranty" in sub.lower() and "warranty" not in l.lower() and re.search(r"parts|labor|motor|compressor", l, re.I): l = f"{l} (warranty)"
                if (l, v, "spec_table") not in pairs: pairs.append((l, v, "spec_table"))
    cr = _crumbs(htm); ld = jsonld_product(htm) or {}
    sku = cr[-1] if cr and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-]{3,15}", cr[-1] or "") and re.search(r"\d", cr[-1]) else None
    mnq = f"BreadcrumbList item: {sku}" if sku else None
    if sku: sku = sku.upper()
    name = clean(re.sub(r"\s*\([A-Z0-9\-]+\)\s*$", "", ld.get("name") or ""))
    cat = cr[2] if len(cr) >= 4 else None; cq = f"BreadcrumbList: {' > '.join(cr[1:3])}" if cat else None; cm = "jsonld"
    if not cat:
        m = re.search(r"\b(robotic|robot|stick|canister|upright|handheld)\b", name, re.I)
        if m: cat, cq = m.group(1), f"name: {name}"
    return {"sku": sku, "skus": [sku] if sku else [], "name": name,
            "category": cat, "category_quote": cq, "category_method": cm,
            "pairs": pairs, "accessories": [], "mn_quote": mnq, "mn_method": "jsonld"}

LG_TYPES = {"stick": ("stick", None), "robot": ("robot", None), "robotic": ("robot", None), "canister": ("canister", None), "upright": ("upright", None), "handheld": ("handheld", None),
            "lightweight": ("upright", None), "lightweight upright": ("upright", None), "cordless stick": ("stick", None), "broom": ("stick", None),
            "portable canister": ("canister", None), "central vacuum": ("central", None),
            "wet and dry": ("wet_dry", None), "backpack": ("backpack", None),
            "carpet cleaning": ("carpet_cleaner", "box_extractor"), "robot vacuums": ("robot", None), "roomba robot vacuums": ("robot", None), "robot vacuums + mops": ("robot", None), "hard floor cleaner": ("wet_clean", "wet_dry_hard_floor"), "cordless vacuum cleaners": ("stick", None),
            "floor washers": ("wet_clean", "wet_dry_hard_floor"), "carpet cleaners": ("carpet_cleaner", None)}

# ---------------------------------------------------------------- JSON-LD only (identity + breadcrumb category; specs not in the HTML)
def jsonld_only(htm, url):
    ld = jsonld_product(htm) or {}; cr = _crumbs(htm)
    sku, mnq = _ld_id(ld, ("sku", "mpn"))
    m = re.search(r"/vacuum-cleaners/([a-z-]+)/[^/]", url)
    cat = m.group(1) if m else None
    name = clean((ld.get("name") or "").split("|")[0])
    return {"sku": sku, "skus": [sku] if sku else [], "name": name, "category": cat,
            "category_quote": f"URL path: /vacuum-cleaners/{cat}/" if cat else None, "category_method": "url", "pairs": [], "accessories": [],
            "mn_quote": mnq, "mn_method": "jsonld"}

# ---------------------------------------------------------------- Tineco (us.tineco.com: JSON-LD Product name + BreadcrumbList; no model number or spec table in the HTML)
TINECO_CATS = {"floor washers": "floor washers", "carpet cleaners": "carpet cleaners", "vacuum cleaners": "cordless vacuum cleaners"}
def tineco_jsonld(htm, url):
    ld = jsonld_product(htm) or {}
    crumbs, links = [], []
    for d in jsonld(htm):
        if isinstance(d, dict) and d.get("@type") == "BreadcrumbList":
            crumbs = [clean(H.unescape(i.get("name") or "")) for i in d.get("itemListElement") or []]
            links = [i.get("item") or "" for i in d.get("itemListElement") or []]
    leaf = crumbs[1] if len(crumbs) > 2 else None
    key = TINECO_CATS.get((leaf or "").lower())
    if key == "cordless vacuum cleaners" and not any("cordless-vacuums" in l for l in links): key = None  # only the cordless-vacuum section maps to stick
    name = clean(H.unescape(ld.get("name") or ""))
    return {"sku": name or None, "skus": [], "name": f"Tineco {name}" if name else "", "category": leaf, "category_key": key,
            "category_quote": f"BreadcrumbList: {' > '.join(crumbs)}" if key else None, "category_method": "jsonld", "simple_types": True,
            "pairs": [], "accessories": [], "mn_quote": f"name: {name}" if name else None, "mn_method": "jsonld"}

# ---------------------------------------------------------------- eufy (us.eufy.com Shopify; products.json disallowed by robots.txt, so product pages only:
# JSON-LD Product name + <title>; no model number or spec table in the HTML -> model name as printed, Tier C)
def eufy_jsonld(htm, url):
    ld = jsonld_product(htm) or {}
    name = clean(H.unescape(ld.get("name") or ""))
    t = re.search(r"<title>(.*?)</title>", htm, re.S); title = clean(t.group(1)) if t else ""
    m = re.search(r"\b(Omni\s+[A-Z]\d+(?:\s+(?:Pro|Ultra|Max))?|RoboVac\s+[A-Z]?\d+[A-Za-z]*(?:\s+(?:Pro|Max|Plus))?)\b", name)
    key = "robot vacuums" if re.search(r"robot vacuum", title, re.I) else None
    return {"sku": m.group(1) if m else None, "skus": [], "name": name.replace("Anker eufy", "eufy"), "category": "Robot Vacuum" if key else None, "category_key": key,
            "category_quote": f"title: {title}" if key else None, "category_method": "page_title", "simple_types": True,
            "pairs": [], "accessories": [], "mn_quote": f"name: {name}" if m else None, "mn_method": "jsonld"}

# ---------------------------------------------------------------- Riccar (Magento/Hyva: attributes-list label/value spans + JSON-LD sku)
def riccar_magento(htm, url):
    pairs = []
    for l, v in re.findall(r'attributes-list__label">\s*(.*?)\s*</span>\s*<span class="attributes-list__value">\s*(.*?)\s*</span>', htm, re.S):
        l, v = lab(l), clean(v)
        if l and v and (l, v, "spec_table") not in pairs: pairs.append((l, v, "spec_table"))
    ld = jsonld_product(htm) or {}
    sku = (ld.get("sku") or "").strip() or None
    cat = next((v for l, v, _ in pairs if l.lower() == "vacuum type"), None); name = clean(ld.get("name") or "")
    cq, cm = (f"Vacuum Type: {cat}", "spec_table") if cat else (None, "spec_table")
    if not cat:
        m = re.search(r"\b(canister|upright|stick)\b", name, re.I)
        if m: cat, cq, cm = m.group(1), f"name: {name}", "jsonld"
    return {"sku": sku, "skus": [sku] if sku else [], "name": name, "category": cat,
            "category_quote": cq, "category_method": cm, "simple_types": True,
            "pairs": pairs, "accessories": [], "mn_quote": f"sku: {sku}" if sku else None, "mn_method": "jsonld"}


# ---------------------------------------------------------------- Numatic (WooCommerce attribute table; model number in the <title>; category from the breadcrumb)
NUMATIC_DRY = {"hi-line", "vacuums", "commercial dry vacuums", "industrial dry vacuums", "hazardous vacuums", "l & m class vacuums", "l &amp; m class vacuums",
               "industrial vacuums", "advanced filtration", "aircraft line", "cordless range",
               "l + m class vacuums", "cleancare"}
NUMATIC_CARPET = {"carpet cleaning"}
NUMATIC_WET = {"professional wet and dry vacuums", "professional wet vacuums"}
def numatic_woo(htm, url):
    pairs = []
    for l, v in re.findall(r'woocommerce-product-attributes-item__label"[^>]*>(.*?)</th>\s*<td class="woocommerce-product-attributes-item__value">(.*?)</td>', htm, re.S):
        l, v = lab(l), clean(re.sub(r"<[^>]+>", " ", v))
        if l and v and (l, v, "spec_table") not in pairs: pairs.append((l, v, "spec_table"))
    t = re.search(r"<title>(.*?)</title>", htm, re.S); title = clean((t.group(1) if t else "").split(" - ")[0].split(" | ")[0])
    m = re.search(r"\b([A-Z]{2,5}\d{2,4}[A-Z0-9]*)\b", title)
    sku = m.group(1) if m else None
    cr = _crumbs(htm); leaf = cr[-2] if len(cr) >= 2 else ""
    key = None
    if leaf.lower() in NUMATIC_WET: key = "wet and dry"
    elif leaf.lower() in NUMATIC_CARPET: key = "carpet cleaning"
    elif leaf.lower() in NUMATIC_DRY:
        key = "backpack" if re.search(r"^RS[AB]?V?\d|ruc ?sac", sku or title, re.I) else ("stick" if re.search(r"\bquick\b", title, re.I) else "canister")
    return {"sku": sku, "skus": [sku] if sku else [], "name": title, "category": leaf or None, "category_key": key,
            "category_quote": ("BreadcrumbList: " + " > ".join(cr)) if cr else None, "category_method": "jsonld", "simple_types": True,
            "pairs": pairs, "accessories": [], "mn_quote": f"title: {title}" if sku else None, "mn_method": "page_title"}

# ---------------------------------------------------------------- iRobot (SFCC: "Specifications" list of <li><strong>Label</strong> (unit): value</li>; JSON-LD sku/name/category)
def irobot_sfcc(htm, url):
    pairs = []
    i = htm.find('id="collapsible-specs"'); j = htm.find("</div>", i) if i >= 0 else -1
    if i >= 0:
        for li in re.findall(r"<li>(.*?)</li>", htm[i:j], re.S):
            t = clean(H.unescape(re.sub(r"<[^>]+>", " ", li)).replace("\xa0", " "))
            m = re.match(r"^([A-Za-z][^:()]{1,60}?)\s*(\([^)]{1,8}\))?\s*:\s*(.+)$", t)
            if not m: continue
            label = f"{m.group(1).strip()} {m.group(2)}" if m.group(2) else m.group(1).strip()
            if (label, m.group(3).strip(), "spec_table") not in pairs: pairs.append((label, m.group(3).strip(), "spec_table"))
        # the store sometimes repeats the dock's dimensions on the robot row (e.g. Max 715: 8.4 x 6.8 x 11.4 in for both); drop the robot row then
        dock = {v for l, v, _ in pairs if re.search(r"dock .*dimensions", l, re.I)}
        pairs = [(l, v, m) for l, v, m in pairs if not (l.lower().startswith("robot dimensions") and v in dock)]
    ld = jsonld_product(htm) or {}
    sku, mnq = _ld_id(ld, ("sku", "mpn"))
    catpath = H.unescape(str(ld.get("category") or "")).strip()  # verbatim for the quote (keeps the ® the page prints)
    leaf = catpath.split(">")[-1].strip() if catpath else None
    name = clean(ld.get("name") or "")
    cq = f"category: {catpath}" if catpath else None
    if re.search(r"hard floor cleaner", name, re.I):  # the Roomba Electro is a cordless wet floor cleaner, filed under robots in the store
        leaf, cq = "hard floor cleaner", f"name: {name}"
    elif clean(leaf or "").lower() not in LG_TYPES and re.search(r"\brobot\b", name, re.I):  # e.g. JSON-LD category "Search Results"
        leaf, cq = "robot", f"name: {name}"
    return {"sku": sku, "skus": [sku] if sku else [], "name": name, "category": leaf or None, "category_key": clean(leaf or "").lower() or None,
            "category_quote": cq, "category_method": "jsonld", "simple_types": True,
            "pairs": pairs, "accessories": [], "mn_quote": mnq, "mn_method": "jsonld"}

# ---------------------------------------------------------------- Kärcher US (server-rendered "Technical data" table; JSON-LD Product for name/category/order number)
KARCHER_LABELS = {"weight without accessories (lb)": "weight (lb)", "power cable (ft)": "cord length (ft)", "rated input power (w)": "input power",
                  "voltage (v)": "voltage", "sound pressure level (db(a))": "noise", "working width (in)": "cleaning path (in)",
                  "cleaning width (in)": "cleaning path (in)", "battery run time (min)": "run time (minutes)", "battery runtime (min)": "run time (minutes)",
                  "charging time (min)": None, "fresh water tank (gal)": "clean water tank capacity", "dirty water tank (gal)": "dirty water tank capacity",
                  "fresh/dirty water tank (gal)": None, "clean water tank (fl. oz)": "clean water tank capacity", "dirty water tank (fl. oz)": "dirty water tank capacity",
                  "dirt container capacity (gal)": "container capacity (gal)", "cable length (ft)": "cord length (ft)",
                  "container capacity (gal)": "container capacity (gal)", "weight (with accessories) (lb)": "net weight (with accys)",
                  "weight incl. battery (lb)": "weight (lb)", "length of cord (ft)": "cord length (ft)", "brush working width (in)": "cleaning path (in)",
                  "working width of vacuum nozzle (in)": "cleaning path (in)", "roller working width (in)": "cleaning path (in)",
                  "battery charging time (h)": "charge time", "clean water tank capacity (oz)": "clean water tank capacity",
                  "dirty water tank capacity (oz)": "dirty water tank capacity", "power (a)": "amperage"}
# not mapped on purpose: "Amps ( W )" (label and unit disagree), "Battery charging time ( min )" and "Battery runtime ( h )" (would need a unit conversion),
# "Battery ( V / Ah )" (two values in one cell)
KARCHER_TYPES = {"floor scrubber": ("floor_scrubber", None), "window vac": ("handheld", "window_vac"), "carpet extractor": ("carpet_cleaner", None),
                 "battery-powered spray extraction cleaner": ("carpet_cleaner", "portable_spot"), "wet and dry vacuum cleaner": ("wet_dry", None),
                 "wet-dry vacuum": ("wet_dry", None), "hard floor cleaner": ("wet_clean", "wet_dry_hard_floor"), "commercial vacuum cleaner": ("upright", "commercial"),
                 "handheld vacuum cleaner": ("handheld", None), "canister vacuum": ("canister", None), "robot vacuum cleaner with wiping function": ("robot", "robot_vacuum_mop"),
                 "backpack vacuum": ("backpack", None)}  # "Escalator cleaner" and the bare "Vacuum cleaner" are left unmapped
def karcher_table(htm, url):
    pairs = []
    i = htm.find(">Technical data<")
    seg = htm[i:i + 200000] if i >= 0 else ""
    k = seg.find("</table>"); seg = seg[:k] if k > 0 else seg
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", seg, re.S):
        tds = [clean(H.unescape(re.sub(r"<[^>]+>", " ", t)).replace("\xa0", " ")) for t in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
        if len(tds) != 2 or not tds[0] or not tds[1]: continue
        if re.search(r"filter.*\(\s*Hz\s*\)", tds[0]): continue  # a row whose label and unit do not match ("Cartridge filter PES ( Hz ): 60"); not recorded
        # the page prints "Label ( unit )"; the quote keeps it exactly, the mapping key is normalised
        if (tds[0], tds[1], "spec_table") not in pairs: pairs.append((tds[0], tds[1], "spec_table"))
    ld = jsonld_product(htm) or {}
    sku, mnq = _ld_id(ld, ("sku", "mpn"))
    name = clean(H.unescape(ld.get("name") or ""))
    cat = clean(H.unescape(str(ld.get("category") or "")))
    return {"sku": sku, "skus": [s for s in (sku, name) if s], "name": f"Kärcher {name}" if name else "", "category": cat or None,
            "category_key": cat.lower() or None, "category_quote": f"category: {cat}" if cat else None, "category_method": "jsonld",
            "simple_types": True, "pairs": pairs, "accessories": [], "mn_quote": mnq, "mn_method": "jsonld",
            "label_map": KARCHER_LABELS}

# ---------------------------------------------------------------- Bosch US (JSON-LD Product additionalProperty = the printed spec table)
BOSCH_LABELS = {"measured weight, ready for op.": "weight", "maximum runtime": "max run time", "silence level": "noise", "contents, dust container": "dust cup capacity"}
def bosch_jsonld(htm, url):
    ld = jsonld_product(htm) or {}
    pairs = []
    for a in ld.get("additionalProperty") or []:
        nm = clean(H.unescape(str(a.get("name") or ""))); v = clean(H.unescape(str(a.get("value") or "")))
        if not nm or not v or len(v) > 60: continue  # long values are marketing paragraphs, not specs
        if a.get("unitText"): v = f"{v} {a['unitText']}"
        if (nm, v, "jsonld") not in pairs: pairs.append((nm, v, "jsonld"))
    sku, mnq = _ld_id(ld, ("mpn", "sku"))  # Bosch US JSON-LD carries "mpn" only: quote it as such
    crumbs = []
    for d in jsonld(htm):
        if isinstance(d, dict) and d.get("@type") == "BreadcrumbList":
            crumbs = [clean(H.unescape(i.get("name") or "")) for i in d.get("itemListElement") or []]
    leaf = next((c for c in crumbs if c.lower() in LG_TYPES or c.lower() == "cordless vacuum cleaners"), None)
    name = clean(H.unescape(ld.get("name") or ""))
    return {"sku": sku, "skus": [sku] if sku else [], "name": f"Bosch {name}" if name else "", "category": leaf, "category_key": (leaf or "").lower() or None,
            "category_quote": f"BreadcrumbList: {' > '.join(crumbs)}" if leaf else None, "category_method": "jsonld", "simple_types": True,
            "pairs": pairs, "accessories": [], "mn_quote": mnq, "mn_method": "jsonld", "label_map": BOSCH_LABELS}
