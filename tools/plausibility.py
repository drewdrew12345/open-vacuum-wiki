#!/usr/bin/env python3
"""Flag spec values that are quoted faithfully but cannot, or probably do not, describe the machine.

verify_quotes.py proves that a source says something. This asks whether what it says makes sense.
It reads data/models and data/families only: no network and no evidence store.

  python3 tools/plausibility.py              # exit 1 when a finding is not handled
  python3 tools/plausibility.py --all        # also print the handled findings
  python3 tools/plausibility.py --tsv        # id, field, rule, value, detail, state

Rules (units are converted before anything is compared):
  range       outside what any machine of that size class has
  electrical  watts do not match amps x volts
  mains       a US page states a 200 V or higher mains rating
  same-length hose length equals cord length, and is longer than any hose of that class
  lb-kg       the two weights disagree
  label       the quoted label names a different thing (package weight, ash capacity)
  unit        the quote prints a different unit from the one recorded
  listed      a value in listed_attributes contradicts the spec
  type        the value does not fit the page's machine type, so one of the two is wrong
  size        a robot taller than 6.5 in was measured with its dock; a stick or upright whose longest side is
              under 31.5 in was measured folded, as a handheld or in its box
  charger     mains voltage recorded for a battery machine
  one-of      the quote prints several values (15/30/60) and the claim keeps one without a note
  part        a part number, type code or replacement name is not printed whole in its own quote
  kind        a part named as one kind of supply is filed as another, such as a belt under filter

A finding is handled in one of two ways:
  doubtful    the claim has `conf: low` and a note that starts "Doubtful:". The site shows both.
  checked     tools/plausibility-checked.yaml has the page, field and exact value with a reason.
              A changed value no longer matches its entry, so it is flagged again.
A checked entry that no longer matches any finding also fails, so the list cannot go stale.
"""
import argparse, collections, os, re, sys
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent
CHECKED = ROOT / "tools" / "plausibility-checked.yaml"
Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
Finding = collections.namedtuple("Finding", "id field rule value detail")

FT, IN, LB, L = 0.3048, 0.0254, 0.45359237, 1.0
UNITS = {
    "length": {"ft": FT, "feet": FT, "foot": FT, "'": FT, "m": 1, "in": IN, "inch": IN, "inches": IN, '"': IN, "mm": .001, "cm": .01},
    "mass": {"lb": LB, "lbs": LB, "pounds": LB, "kg": 1, "g": .001},
    "volume": {"l": 1, "liter": 1, "liters": 1, "litre": 1, "litres": 1, "ml": .001, "gal": 3.785, "gallon": 3.785, "gallons": 3.785,
               "qt": .946, "qt (us)": .946, "oz": .02957, "cu. ft.": 28.317},
    "time": {"h": 60, "min": 1, "s": 1 / 60},
}
# field: (dimension, unit assumed when none is recorded, low, high, high for commercial machines) in base units m, kg, L, min
RANGES = {
    "weight_lb": ("mass", "lb", .2, 32, 400), "weight_kg": ("mass", "kg", .2, 32, 400),
    "cord_length_ft": ("length", "ft", 1.2, 16, 31), "hose_length_ft": ("length", "ft", .3, 7.7, 16),
    "operating_radius_ft": ("length", "ft", 2, 18, 25),
    "cleaning_width_in": ("length", "in", .07, .62, 1.3), "width_in": ("length", "in", .08, .8, 1.5),
    "height_in": ("length", "in", .06, 1.4, 1.6), "depth_in": ("length", "in", .08, 1.4, 2),
    "charge_time_h": ("time", "h", 20, 1500, 1500), "runtime_min": ("time", "min", 5, 420, 600),
    "dust_cup_capacity": ("volume", "L", .04, 6, 60), "bin_capacity": ("volume", "L", .04, 6, 60),
    "bag_capacity": ("volume", "L", .3, 20, 80), "tank_capacity_gal": ("volume", "gal", 1.5, 115, 400),
    "clean_tank_capacity": ("volume", "L", .1, 9, 150), "dirty_tank_capacity": ("volume", "L", .1, 9, 150),
    "water_tank_capacity": ("volume", "L", .05, 10, 150),
    "motor_power_w": (None, None, 15, 2400, 3700), "motor_current_a": (None, None, .5, 16, 30),
    "voltage_v": (None, None, 3, 240, 240), "sound_dba": (None, None, 40, 95, 95),
    "suction_pa": (None, None, 400, 40000, 40000), "airflow_cfm": (None, None, 10, 220, 400),
    "airflow_ls": (None, None, 5, 104, 190), "water_lift_in": (None, None, 10, 160, 160), "air_watts": (None, None, 10, 1000, 1000),
}
# (machine type, field): (low, high, why) in the same base units. Tighter than RANGES because the type is known.
BY_TYPE = {
    ("handheld", "weight_lb"): (0, 5, "a handheld"), ("handheld", "weight_kg"): (0, 5, "a handheld"),
    ("handheld", "cleaning_width_in"): (0, .22, "a handheld"),
    ("stick", "weight_lb"): (0, 7, "a stick vacuum"), ("stick", "weight_kg"): (0, 7, "a stick vacuum"),
    ("upright", "weight_lb"): (1.8, 400, "an upright"), ("upright", "weight_kg"): (1.8, 400, "an upright"),
    ("canister", "weight_lb"): (1.8, 400, "a canister"), ("canister", "weight_kg"): (1.8, 400, "a canister"),
    ("wet_clean", "weight_lb"): (1.8, 400, "a wet floor cleaner"), ("wet_clean", "weight_kg"): (1.8, 400, "a wet floor cleaner"),
    ("robot", "weight_lb"): (0, 6, "a robot without its dock"), ("robot", "weight_kg"): (0, 6, "a robot without its dock"),
    ("robot", "bin_capacity"): (0, 1.5, "a bin inside a robot"), ("robot", "dust_cup_capacity"): (0, 1.5, "a bin inside a robot"),
}
RELATED = {"electrical": ("motor_power_w", "motor_current_a", "voltage_v"), "lb-kg": ("weight_lb", "weight_kg"), "same-length": ("hose_length_ft", "cord_length_ft")}
WRONG_LABEL = [
    ({"weight_lb", "weight_kg"}, r"^(?!.*\b(net|body)\b).*\b(package|packaged|packing|shipping|ship|gross|box|carton|shipment)\b", "a packed weight"),
    ({"dimensions", "width_in", "height_in", "depth_in"}, r"\b(package|packaged|packing|shipping|gross|box|carton)\b", "packed dimensions"),
    ({"bag_capacity"}, r"\bash\b", "ash capacity, not a bag"),
    ({"cord_length_ft"}, r"^(?!.*\b(cord|cable)\b).*\b(hose|radius|reach)\b", "something other than the cord"),
    ({"hose_length_ft"}, r"^(?!.*\bhose\b).*\b(cord|cable|radius)\b", "something other than the hose"),
    ({"runtime_min"}, r"\bcharg(e|ing) time\b", "charging time"),
    ({"charge_time_h"}, r"\b(run ?time|running time)\b", "running time"),
    ({"dust_cup_capacity", "bin_capacity"}, r"^(?!.*\b(dust ?bin|dust ?box|dust ?cup|dirt ?cup)\b).*\b(water|dock|station)\b", "a water tank or dock"),
]
COMMERCIAL_BRANDS = {"tennant", "numatic", "lindhaus", "nilfisk", "karcher", "fein"}


def number(v):
    """All numbers in a value, reading 3/4 and 1 1/2 as fractions, 25,2 as 25.2 and 12,000 as 12000."""
    t = str(v).replace("¾", " 3/4").replace("½", " 1/2").replace("¼", " 1/4")
    t = re.sub(r"(\d),(\d{3})(?!\d)", r"\1\2", t)
    t = re.sub(r"(\d),(\d{1,2})(?!\d)", r"\1.\2", t)
    t = re.sub(r"(\d+)(?:\s+|-)(\d+)/(\d+)", lambda m: str(int(m[1]) + int(m[2]) / int(m[3])), t)
    t = re.sub(r"(?<![\d.])(\d+)/(\d+)(?=\s|$|\s*gal)", lambda m: str(int(m[1]) / int(m[2])) if int(m[2]) and int(m[1]) < int(m[2]) and int(m[2]) <= 16 else m[0], t)
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?|\.\d+", t)]


def base(field, claim):
    """[numbers in base units] or [] when the value has no single plain number or range."""
    dim, default = RANGES[field][:2]
    raw = re.sub(r"^\s*\d+\s*x\s+(?=\d)", "", str(claim.get("v")))  # "2 x 70": two batteries, 70 each
    if re.search(r"/|\bX\d|\bG\d|%|hr|hour", raw) and not re.fullmatch(r"\s*(\d+[ -])?\d+/\d+\s*", raw):
        return []
    ns = number(raw)
    if not ns or len(ns) > 2:
        return []
    if not dim:
        return ns
    unit = str(claim.get("unit") or "").strip().lower()
    if not unit:
        m = re.search(r"\d\s*([a-z.]+)\s*$", raw.lower())
        unit = m[1] if m else default.lower()
    f = UNITS[dim].get(unit) or UNITS[dim].get(unit.rstrip("s"))
    return [n * f for n in ns] if f else []


def sides(claim):
    """The three sides in metres, or None when the value is not three plain numbers. Bare numbers of 130 and up are mm."""
    text = str(claim.get("v"))
    outside = re.sub(r"\([^()]*\)", " ", text)  # "350 x 350 x 103.8 mm (13.8 x 13.8 x 4.1 in)"
    text = outside if len(number(outside)) >= 3 else text
    ns = number(text)
    m = re.search(r"(?i)(mm|cm|inch(?:es)?|in\b|[\"”″])", text)
    unit = str(claim.get("unit") or (m[1] if m else "")).strip().lower().replace("”", '"').replace("″", '"')
    f = UNITS["length"].get(unit) or (.001 if ns and max(ns) >= 130 else None)
    return [n * f for n in ns] if len(ns) == 3 and f else None


def is_commercial(page):
    text = f"{page.get('type')} {page.get('subtype')} {page.get('name')}".lower()
    return page.get("brand") in COMMERCIAL_BRANDS or any(w in text for w in ("commercial", "scrubber", "sweeper", "extractor", "industrial", "central", "burnisher"))


def quoted_unit(field, claim):
    """(value printed next to a unit in the quote, unit) pairs for the claimed number."""
    dim = RANGES.get(field, (None,))[0]
    if not dim:
        return []
    names = sorted(UNITS[dim], key=len, reverse=True)
    v = re.escape(str(claim.get("v")).strip())
    return re.findall(rf"(?<![\d.,]){v}\s*({'|'.join(map(re.escape, names))})(?![a-z])", str(claim.get("quote")).lower())


PART_KEYS = ("part_number", "type_code", "replacement_name")


def printed(value, quote):
    """True when the quote prints this value whole. Letter case, spaces and hyphens may differ; 4275 inside 14275 does not count."""
    marks = [re.escape(c) for c in str(value).casefold() if c.isalnum()]
    return bool(marks) and bool(re.search(r"(?<![^\W_])(?:sku)?" + r"[\W_]*".join(marks) + r"(?![^\W_])", str(quote).casefold()))


KIND_NAMES = {
    "belt": r"belts?", "bag": r"(?:dust ?)?bags?", "filter": r"filters?", "battery": r"batter(?:y|ies)",
    "brush_roll": r"brush ?rolls?|roller brush", "mop_pad": r"(?:mop(?:ping)?|wiping) (?:pad|cloth)s?",
}


def misfiled(item):
    """The kind a part's name states when it is filed as another. A name that fits two kinds, "filter bag", states none."""
    kind = item.get("kind") or item.get("category")
    named = [k for k, words in KIND_NAMES.items() if re.search(rf"\b(?:{words})\b", str(item.get("name") or "").lower())]
    return named[0] if len(named) == 1 and kind in KIND_NAMES and kind != named[0] else None


def check_parts(page):
    out = []
    for group in ("consumables", "parts"):
        for i, item in enumerate(page.get(group) or []):
            if isinstance(item, dict) and misfiled(item):
                field = "kind" if "kind" in item else "category"
                out.append(Finding(page["id"], f"{group}[{i}].{field}", "kind", str(item["name"]), f"named as a {misfiled(item)}, filed as {item[field]}"))
            for key in PART_KEYS:
                c = item.get(key) if isinstance(item, dict) else None
                if isinstance(c, dict) and c.get("v") is not None and not printed(c["v"], c.get("quote") or ""):
                    out.append(Finding(page["id"], f"{group}[{i}].{key}", "part", str(c["v"]), "the quote does not print it"))
    return out


def check(page):
    out, pid = check_parts(page), page["id"]
    specs = {k: c for k, c in (page.get("specs") or {}).items() if isinstance(c, dict) and c.get("v") is not None}
    big, n = is_commercial(page), {}

    def add(field, rule, detail):
        out.append(Finding(pid, field, rule, str(specs[field]["v"]), detail))

    for f, c in specs.items():
        quote = str(c.get("quote") or "").lower()
        for fields, pat, what in WRONG_LABEL:
            if f in fields and re.search(pat, quote):
                add(f, "label", f"the quote describes {what}")
        if f not in RANGES:
            continue
        vals = base(f, c)
        if not vals:
            continue
        n[f] = vals
        dim, default, lo, hi, hib = RANGES[f]
        top = hib if big else hi
        if min(vals) < lo or max(vals) > top:
            add(f, "range", f"{min(vals):g} to {max(vals):g} is outside {lo:g} to {top:g} ({ {'mass': 'kg', 'length': 'm', 'volume': 'L', 'time': 'min'}.get(dim, 'as printed')})")
        units = quoted_unit(f, c)
        if units:
            rec = UNITS[dim].get(str(c.get("unit") or default).strip().lower())
            if rec and all(abs(UNITS[dim][u] - rec) / rec > .01 for u in units):
                add(f, "unit", f"the quote prints {units[0]}, the claim records {c.get('unit') or default}")
        rule = BY_TYPE.get((page.get("type"), f))
        if rule and not big and not rule[0] <= max(vals) <= rule[1]:
            add(f, "type", f"{max(vals):g} does not fit {rule[2]}")
        if not c.get("note") and re.search(rf"(?<![\d/]){re.escape(str(c['v']))}/\d+(/\d+)*\s*(min|h)", quote) and dim == "time":
            add(f, "one-of", "the quote prints several values")
    size = sides(specs["dimensions"]) if "dimensions" in specs and not big else None
    if size and page.get("type") == "robot" and min(size) > .165:
        add("dimensions", "size", f"{min(size) / IN:.1f} in on its smallest side, too tall for a robot without its dock")
    if size and page.get("type") in ("stick", "upright") and max(size) < .8:
        add("dimensions", "size", f"{max(size) / IN:.1f} in on its longest side, too short for a standing {page['type']}")
    for f in ("dirty_tank_capacity", "clean_tank_capacity"):
        if f in specs and page.get("type") in ("upright", "canister", "handheld", "stick"):
            add(f, "type", "a dry vacuum has no water tanks; a dirt bin belongs in dust_cup_capacity")
    one = {k: v[0] for k, v in n.items() if len(v) == 1}

    volts = n.get("voltage_v")
    if page.get("region") == "US" and volts and min(volts) >= 200:
        add("voltage_v", "mains", "US page, but US outlets are 120 V")
    light = min([x for k in ("weight_lb", "weight_kg") for x in n.get(k, [])] or [99])
    if volts and max(volts) >= 100 and (page.get("type") == "robot" or "cordless" in str(page.get("name")).lower() or "battery" in specs
                                        or "runtime_min" in specs or (page.get("type") == "handheld" and light < .5)):
        add("voltage_v", "charger", "a battery machine does not run on mains voltage")
    w, a = one.get("motor_power_w"), one.get("motor_current_a")
    if w and a:
        options = volts or [120]
        if not any(.7 <= w / (a * v) <= 1.35 for v in options):
            add("motor_power_w", "electrical", f"{w:g} W does not match {a:g} A at {'/'.join(f'{v:g}' for v in options)} V ({a * options[0]:.0f} W)")
    hose, cord = one.get("hose_length_ft"), one.get("cord_length_ft")
    if hose and cord and abs(hose - cord) < .01 and hose > 4.6:
        add("hose_length_ft", "same-length", "identical to the cord length")
    lb, kg = one.get("weight_lb"), one.get("weight_kg")
    if lb and kg and abs(lb - kg) > max(.12 * kg, .3):
        add("weight_lb", "lb-kg", f"{lb:.2f} kg against {kg:.2f} kg")

    listed = {str(x.get("label", "")).strip().lower(): str(x.get("value", "")) for x in page.get("listed_attributes") or [] if isinstance(x, dict)}
    for label, field in (("hose length", "hose_length_ft"), ("cord length", "cord_length_ft"), ("item weight", "weight_lb"), ("weight", "weight_lb")):
        m = re.fullmatch(r"\s*([\d.]+)\s*([a-zA-Z.]+)\s*", listed.get(label, ""))
        dim = RANGES[field][0]
        f = m and UNITS[dim].get(m[2].lower().rstrip("."))
        if f and field in one and abs(float(m[1]) * f - one[field]) > .2 * one[field]:
            add(field, "listed", f"listed attribute says {listed[label]}")
    return out


def load(kinds=("models", "families")):
    for kind in kinds:
        for p in sorted((ROOT / "data" / kind).rglob("*.yaml")):
            text = p.read_text(encoding="utf-8")
            if re.search(r"^(specs|consumables|parts):", text, re.M):
                d = yaml.load(text, Loader=Loader)
                if isinstance(d, dict) and d.get("id"):
                    yield p, d


def evaluate(pages, checked):
    """[(finding, state)] with state open, doubtful or checked, and the checked entries that matched nothing."""
    used, rows = set(), []
    doubtful = lambda c: isinstance(c, dict) and c.get("conf") == "low" and str(c.get("note") or "").startswith("Doubtful:")
    index = {(e["id"], e["field"], e["rule"], str(e["v"])): i for i, e in enumerate(checked)}
    for page in pages:
        for f in check(page):
            i = index.get((f.id, f.field, f.rule, f.value))
            if i is not None:
                used.add(i); state = "checked"
            elif any(doubtful((page.get("specs") or {}).get(k)) for k in RELATED.get(f.rule, (f.field,))):
                state = "doubtful"
            else:
                state = "open"
            rows.append((f, state))
    return rows, [e for i, e in enumerate(checked) if i not in used]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true"); ap.add_argument("--tsv", action="store_true")
    a = ap.parse_args()
    checked = ((yaml.safe_load(CHECKED.read_text(encoding="utf-8")) or {}).get("checked") or []) if CHECKED.exists() else []
    pages = [d for _, d in load()]
    rows, stale = evaluate(pages, checked)
    for f, state in rows:
        if a.tsv or a.all or state == "open":
            print("\t".join([f.id, f.field, f.rule, f.value, f.detail, state]))
    for e in stale:
        print(f"{e['id']}\t{e['field']}\t{e['rule']}\t{e['v']}\tchecked entry matches no finding; remove it\tstale")
    c = collections.Counter(s for _, s in rows)
    print(f"plausibility: {len(pages)} pages with specs or parts, {c['open']} open, {c['doubtful']} doubtful, {c['checked']} checked, {len(stale)} stale", file=sys.stderr)
    return 1 if c["open"] or stale else 0


if __name__ == "__main__":
    sys.exit(main())
