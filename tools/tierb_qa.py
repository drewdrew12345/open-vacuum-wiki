#!/usr/bin/env python3
"""Tier B QA: re-fetch a ~5% sample (min 3) of each brand's Tier B pages from the live manufacturer page and check every
auto-extracted claim against it, independently of the extractor:
  * the label and the value of the recorded "Label: value" quote both appear on the live page, within 400 characters of each other
    (identity quotes such as "sku: X" only need the value);
  * the stored value is plausible for its field (range checks catch label->field mis-mappings and unit slips).
The live copy goes to cache/qa/; the crawl cache the pages were built from is left untouched.
Brands whose error rate is over 2% are listed for demotion to Tier C (tools/crawl_brands.yaml status: tier_c_only).
  python3 tools/tierb_qa.py [brand ...]"""
import sys, os, re, glob, math, random, shutil, html, json, datetime, yaml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from crawl import Crawler, HostBlocked, Disallowed, to_uri

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RANGES = {"weight_lb": (0.3, 120), "weight_kg": (0.15, 55), "cord_length_ft": (4, 120), "cleaning_width_in": (2, 40), "runtime_min": (2, 400),
          "charge_time_h": (0.2, 12), "motor_current_a": (0.3, 16), "power_w": (5, 2500), "motor_power_w": (5, 2500), "voltage_v": (3, 240), "battery_v": (3, 60),
          "sound_dba": (40, 110), "suction_pa": (300, 30000), "operating_radius_ft": (3, 150)}

def norm(s): return re.sub(r"\s+", " ", s).strip().lower()
def page_text(body):
    raw = html.unescape(body.decode("utf-8", "replace"))
    raw = raw.replace('\\"', '"').replace("\\/", "/").replace("\\u0026", "&")
    return norm(re.sub(r"<[^>]+>", " ", raw)) + " || " + norm(raw)

def claims(doc):
    out = [("model_number", doc["model_number"])]
    if doc.get("type_basis"): out.append(("type_basis", doc["type_basis"]))
    out += [(k, c) for k, c in (doc.get("specs") or {}).items()]
    out += [("consumable:" + (c.get("name") or ""), c["part_number"]) for c in doc.get("consumables") or [] if c.get("part_number")]
    out += [("part:" + (c.get("name") or ""), c["part_number"]) for c in doc.get("parts") or [] if c.get("part_number")]
    return out

def near(text, a, b, win=400):
    for m in re.finditer(re.escape(a), text):
        if b in text[max(0, m.start() - win): m.end() + win]: return True
    return False

HEAVY = {"floor_scrubber", "carpet_cleaner", "commercial_upright", "wet_dry"}  # commercial machines: walk-behind scrubbers and box extractors weigh far more than 120 lb
def check(key, c, text, wtype=None):
    q = norm(c.get("quote") or "")
    if c.get("method") == "data_layer" and q.startswith("add-ons & accessories:"):
        # composite quote (list heading + item name + part number, which the page shows in separate elements)
        pn = norm(str(c["v"])); nm = q.split(":", 1)[1].strip()[: -len(pn)].strip() if q.endswith(pn) else ""
        if pn not in text: return f"part number '{pn}' not on live page"
        if nm and not near(text, pn, nm, 1500): return f"item name '{nm}' not near part number on live page"
        return None
    if ":" in q and c.get("method") in ("spec_table", "data_layer", "page_title", "jsonld") and not q.startswith(("sku:", "breadcrumblist item:", "name:", "breadcrumblist:", "url path:")):
        # the label itself may contain a colon ("Lowest Noise: (at Quiet Mode): 62 dB(A)"): try every split point
        why = None
        for i in [m.start() for m in re.finditer(":", q)]:
            lab, val = q[:i].strip(), q[i + 1:].strip(); val_core = val[:60]
            if lab not in text: why = why or f"label '{lab}' not on live page"; continue
            if val_core not in text: why = why or f"value '{val_core}' not on live page"; continue
            if not near(text, lab, val_core): why = why or "label and value not adjacent on live page"; continue
            why = None; break
        if why: return why
    else:
        if c.get("method") == "shopify_json": return None  # catalogue identity, checked against products.json at build time
        if norm(str(c["v"])) not in text: return f"value '{c['v']}' not on live page"
    CAP = {"ml": (30, 8000), "l": (0.03, 40), "oz": (1, 300), "fl oz": (1, 300), "qt": (0.05, 40), "gal": (0.02, 20), "cups": (0.1, 40)}
    if key in ("dust_cup_capacity", "bin_capacity", "clean_tank_capacity", "dirty_tank_capacity", "water_tank_capacity", "bag_capacity"):
        u = (c.get("unit") or "").lower(); rng = CAP.get(u)
        try: x = float(str(c["v"]).replace(",", ""))
        except ValueError: return f"non-numeric value for {key}"
        if rng and not (rng[0] <= x <= rng[1]): return f"value {x} {u} outside plausible range for {key}"
        if not rng: return f"unknown unit '{u}' for {key}"
    if key in RANGES:
        try:
            x = float(str(c["v"]).replace(",", "")); lo, hi = RANGES[key]
            if key == "weight_lb" and wtype in HEAVY: hi = 900
            if key == "charge_time_h" and wtype == "floor_scrubber": hi = 24  # lead-acid/AGM scrubber batteries: 10 to 15 h charges are normal
            if not (lo <= x <= hi): return f"value {x} outside plausible range {lo}-{hi} for {key}"
        except ValueError: return f"non-numeric value for {key}"
    return None

def main(brands, seed=20261102, frac=0.05, minimum=3, tag=""):
    cr = Crawler(); random.seed(seed)
    byb = {}
    for p in sorted(glob.glob(os.path.join(ROOT, "data", "models", "*", "*.yaml"))):
        d = yaml.safe_load(open(p)) or {}
        if d.get("tier") == "B" and (not brands or d["brand"] in brands): byb.setdefault(d["brand"], []).append(d)
    res = {}
    for b, docs in sorted(byb.items()):
        n = min(len(docs), max(minimum, math.ceil(frac * len(docs))))
        sample = random.sample(docs, n); r = {"pages": len(docs), "sampled": n, "claims": 0, "errors": [], "live": 0, "notes": []}
        for d in sample:
            url = to_uri(d["auto"]["page_url"]); cp = cr._cache_path(url)
            keep = {ext: open(cp + ext, "rb").read() for ext in (".body", ".json") if os.path.exists(cp + ext)}
            try:
                meta, body = cr.get(url, fresh=True); live = True
            except (HostBlocked, Disallowed) as e:
                r["notes"].append(f"{d['id']}: live re-fetch not possible ({e}); checked against the build-time copy only")
                meta, body = cr.cached(url); live = False
            finally:
                qd = os.path.join(ROOT, "cache", "qa", os.path.basename(os.path.dirname(cp))); os.makedirs(qd, exist_ok=True)
                for ext in (".body", ".json"):
                    if os.path.exists(cp + ext) and keep.get(ext) != open(cp + ext, "rb").read(): shutil.copy(cp + ext, os.path.join(qd, os.path.basename(cp) + ext))
                for ext, data in keep.items(): open(cp + ext, "wb").write(data)
            if meta["status"] != 200:
                r["notes"].append(f"{d['id']}: live page HTTP {meta['status']} (not counted as a data error)"); continue
            r["live"] += live
            text = page_text(body)
            for key, c in claims(d):
                r["claims"] += 1
                why = check(key, c, text, "commercial_upright" if d.get("subtype") in ("commercial", "wide_area") else d.get("type"))
                if why: r["errors"].append({"id": d["id"], "field": key, "quote": c.get("quote"), "v": c.get("v"), "why": why, "url": d["auto"]["page_url"]})
        r["rate"] = (len(r["errors"]) / r["claims"]) if r["claims"] else None
        res[b] = r; print(b, {k: (v if k != "errors" else len(v)) for k, v in r.items() if k != "notes"}, flush=True)
    json.dump(res, open(os.path.join(ROOT, "cache", "qa", f"tierb_qa{tag}.json"), "w"), indent=1, default=str)
    return res

def write_report(res):
    L = ["# Tier B QA", "", f"Run {datetime.date.today().isoformat()} by `tools/tierb_qa.py`. For each brand a ~5% sample (minimum 3 pages) of Tier B pages",
         "was re-fetched from the live manufacturer page through the polite crawler, and every auto-extracted claim on those pages was checked",
         "against the live page independently of the extractor: the recorded label and value must both appear, within 400 characters of each",
         "other, and numeric values must be plausible for their field. Rule: a brand with an error rate over 2% is demoted to Tier C.", "",
         "| Brand | Tier B pages | Sampled | Re-fetched live | Claims checked | Errors | Error rate | Outcome |", "|---|---|---|---|---|---|---|---|"]
    for b, r in res.items():
        rate = "n/a" if r["rate"] is None else f"{100 * r['rate']:.1f}%"
        out = "demote to C" if (r["rate"] or 0) > 0.02 else ("keep B" if r["live"] else "keep B (cache only, see notes)")
        L.append(f"| {b} | {r['pages']} | {r['sampled']} | {r['live']} | {r['claims']} | {len(r['errors'])} | {rate} | {out} |")
    L += ["", "## Errors", ""]
    for b, r in res.items():
        for e in r["errors"]: L.append(f"- **{b}** `{e['id']}` {e['field']}: {e['why']} (quote `{e['quote']}`, stored `{e['v']}`) <{e['url']}>")
    if not any(r["errors"] for r in res.values()): L.append("None.")
    L += ["", "## Notes", ""]
    for b, r in res.items():
        for n in r["notes"]: L.append(f"- **{b}** {n}")
    L += ["", "Live copies fetched for this check are kept in `cache/qa/` (not committed); the build-time cache is unchanged.", ""]
    open(os.path.join(ROOT, "reports", "tierb-qa.md"), "w").write("\n".join(L))

def append_pass(res, title):
    """insert a pass section (table + findings) into reports/tierb-qa.md, before '## Decisions'"""
    L = [f"## {title}", "", "| Brand | Tier B pages | Sampled | Re-fetched live | Claims checked | Errors | Error rate | Outcome |", "|---|---|---|---|---|---|---|---|"]
    for b, r in res.items():
        rate = "n/a" if r["rate"] is None else f"{100 * r['rate']:.1f}%"
        out = "**demote to C**" if (r["rate"] or 0) > 0.02 else ("keep B" if r["live"] else "keep B (cache only, see notes)")
        L.append(f"| {b} | {r['pages']} | {r['sampled']} | {r['live']} | {r['claims']} | {len(r['errors'])} | {rate} | {out} |")
    errs = [f"- **{b}** `{e['id']}` {e['field']}: {e['why']} (quote `{e['quote']}`, stored `{e['v']}`) <{e['url']}>" for b, r in res.items() for e in r["errors"]]
    notes = [f"- **{b}** {n}" for b, r in res.items() for n in r["notes"]]
    L += ["", "Errors:" if errs else "Errors: none.", *errs]
    if notes: L += ["", "Notes:", *notes]
    L.append("")
    p = os.path.join(ROOT, "reports", "tierb-qa.md"); t = open(p).read()
    i = t.find("## Decisions")
    t = (t[:i] + "\n".join(L) + "\n" + t[i:]) if i >= 0 else (t.rstrip() + "\n\n" + "\n".join(L))
    open(p, "w").write(t)

if __name__ == "__main__":
    a = sys.argv[1:]
    seed = int(a[a.index("--seed") + 1]) if "--seed" in a else 20261102
    frac = float(a[a.index("--frac") + 1]) if "--frac" in a else 0.05
    tag = a[a.index("--tag") + 1] if "--tag" in a else ""
    brands = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or not a[i - 1].startswith("--"))]
    # usage: tierb_qa.py roborock dreame --frac 0.1 --seed 11 --tag _p3 --append "Pass 3: new brands, about 10%, seed 11"
    res = main(brands, seed, frac, 3, tag)
    if "--append" in a: append_pass(res, a[a.index("--append") + 1])
