#!/usr/bin/env python3
"""Build the vacuum wiki static site from data/ YAML.

stdlib + PyYAML only. Does not read cache/ and does not run the quote
validator (tools/validate.py). Optional --validate-schema checks document
shape without source-text verification.

  python3 site/build.py
  python3 site/build.py --validate-schema
  python3 site/build.py --validate-schema --check-only
"""
from __future__ import annotations

import argparse
import collections
import datetime
import gzip
import html
import itertools
import json
import os
import posixpath
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import page_status  # noqa: E402  full, partial or stub, from the facts on the page
import imagetypes  # noqa: E402  what a picture is (photo, manual page, spec sheet, ...); only photos may lead

try:
    import yaml
except ImportError:
    sys.stderr.write("PyYAML is required: pip install pyyaml\n")
    sys.exit(1)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SCHEMA = ROOT / "schema" / "wiki.schema.yaml"
STATIC = Path(__file__).resolve().parent / "static"
_SITE_CFG = Path(__file__).resolve().parent / "site.yaml"
LAUNCH_MODE = str((yaml.safe_load(_SITE_CFG.read_text()) or {}).get("launch_mode", "public")) if _SITE_CFG.exists() else "public"  # demo: unlicensed placeholder pictures allowed (flagged)
# A public build (WIKI_PUBLIC=1) always uses public image mode, whatever site.yaml says: unlicensed-demo pictures
# (manufacturer/retailer photos and the rehosted manual-page renders) are dropped at load time, so no page, gallery,
# caption or "Demo placeholder" label can reach a public build. main() re-checks the rendered HTML and fails if any slipped through.
PUBLIC_BUILD = os.environ.get("WIKI_PUBLIC") == "1"
if PUBLIC_BUILD and LAUNCH_MODE != "public":
    sys.stderr.write(f"note: WIKI_PUBLIC=1 forces public image mode (site.yaml launch_mode: {LAUNCH_MODE}); unlicensed-demo pictures are left out\n")
    LAUNCH_MODE = "public"
DEFAULT_OUT = Path(__file__).resolve().parent / "out"
OUT_MARKER = ".vacuum-wiki-build"  # written into every output folder, so a later build knows it may empty it
# Pictures are NOT in git: bytes live in Cloudflare R2 (served at /img/... by functions/img/[[path]].js) and locally in
# an asset dir outside the repo. Default (remote) mode writes no image bytes into the output; WIKI_LOCAL_ASSETS=/path
# (dir containing img/) copies them into the output for local previews and screenshots. See reports/assets-r2.md.
ASSET_MANIFEST = ROOT / "data" / "assets-manifest.json"
LOCAL_ASSETS = os.environ.get("WIKI_LOCAL_ASSETS") or None
_MANIFEST_CACHE = []


def asset_manifest():
    if not _MANIFEST_CACHE:
        m = {}
        if ASSET_MANIFEST.exists():
            d = json.loads(ASSET_MANIFEST.read_text(encoding="utf-8"))
            m = d.get("files", d)
        _MANIFEST_CACHE.append(m)
    return _MANIFEST_CACHE[0]

KINDS_WITH_PAGES = (
    "model", "family", "manufacturer", "history_event", "tech_milestone",
    "chemical", "bag_type",
)
REQUIRED = {
    "model": ["kind", "id", "brand", "name", "model_number", "type", "status", "sources"],  # family: Tier A only
    "family": ["kind", "id", "brand", "name", "type", "models", "sources", "status"],
    "bag_type": ["kind", "id", "brand", "code", "sources"],
    "fitting_chart": ["kind", "fittings", "relations"],
    "spec_cluster": ["kind", "id", "name", "type", "alias_labels", "identity_evidence", "accuracy", "specs_as_listed", "sources", "status"],
    "history_event": ["kind", "id", "date", "date_status", "date_claims", "type", "title", "description", "claims", "sources"],
    "manufacturer": ["kind", "id", "name", "founded", "hq", "relations", "sources"],
    "tech_milestone": ["kind", "id", "technology", "first_known", "predecessors", "successors", "events", "description", "sources"],
    "lineage_set": ["kind", "id", "brand", "edges"],
    "timeline": ["kind", "id", "generated_by", "eras"],
    "chemical": ["kind", "id", "brand", "name", "consumable_kind", "sources"],
    "recall": ["kind", "id", "agency", "recall_number", "date", "title", "url", "hazard", "models", "sources"],
    "part_listings": ["kind", "id", "brand", "tier", "auto", "items"],
    "image_set": ["kind", "id", "target_kind", "target", "images"],
    "video_set": ["kind", "id", "target_kind", "target", "videos"],
}
SOURCE_REQUIRED = ["url", "title", "source_type", "retrieved", "sha256"]
CLAIM_REQUIRED = ["v", "src", "quote", "conf"]
REF_REQUIRED = ["src", "quote"]
LISTED_REQUIRED = ["v", "src", "retrieved", "quote", "provenance", "display_label"]

# Every top-level field we know how to put on a page (or fold into another page).
RENDERED_KEYS = {
    "model": {
        "kind", "id", "brand", "family", "name", "model_number", "type", "subtype",
        "use_surface", "cleaning_methods", "converts_with", "region", "years",
        "variants", "specs", "consumables", "parts", "attachments", "fit",
        "issues", "maintenance", "accuracy", "inherit_from_family", "sources",
        "status", "todo", "tier", "auto", "type_basis", "listed_attributes", "aliases",
    },
    "family": {
        "kind", "id", "brand", "name", "type", "subtype", "cleaning_methods",
        "converts_with", "years", "summary", "models", "covered_model_numbers",
        "specs", "consumables", "parts", "attachments", "fit", "issues",
        "maintenance", "sources", "status", "todo",
    },
    "bag_type": {"kind", "id", "brand", "code", "part_numbers", "notes", "sources"},
    "part_listings": {"kind", "id", "brand", "tier", "auto", "items"},
    "image_set": {"kind", "id", "target_kind", "target", "images"},
    "video_set": {"kind", "id", "target_kind", "target", "videos"},
    "recall": {
        "kind", "id", "agency", "recall_number", "date", "title", "url", "api_url", "brands", "product", "units",
        "hazard", "remedy", "scope", "component_only", "models", "pages", "sources",
    },
    "chemical": {
        "kind", "id", "brand", "name", "consumable_kind", "method", "heat",
        "chemical_for", "region", "notes", "sources",
    },
    "manufacturer": {
        "kind", "id", "name", "aka", "founded", "founders", "hq", "summary",
        "key_dates", "relations", "brands_in_wiki", "gaps", "sources",
    },
    "history_event": {
        "kind", "id", "date", "date_status", "date_claims", "type", "subtype",
        "title", "description", "manufacturers", "tech", "claims", "disputes",
        "notes", "sources",
    },
    "tech_milestone": {
        "kind", "id", "technology", "first_known", "predecessors", "successors",
        "events", "description", "evolution", "disputes", "sources",
    },
    "timeline": {"kind", "id", "title", "generated_by", "eras", "tech_chains", "counts"},
    "fitting_chart": {"kind", "fittings", "relations"},
    "spec_cluster": {
        "kind", "id", "name", "type", "oem", "alias_labels", "identity_evidence",
        "accuracy", "specs_as_listed", "consumables_as_listed", "sources", "status", "todo",
    },
    "lineage_set": {"kind", "id", "brand", "method", "edges"},
}

SPEC_LABELS = {
    "motor_power_w": "Motor power",
    "motor_current_a": "Motor current",
    "rated_current_a": "Machine current rating",
    "brush_motor_w": "Brush motor",
    "water_lift_in": "Water lift",
    "airflow_cfm": "Airflow",
    "sound_dba": "Sound",
    "weight_lb": "Weight",
    "weight_kg": "Weight",
    "cord_length_ft": "Cord length",
    "suction_control": "Suction control",
    "storage_park_system": "Park system for storage",
    "suction_wand": "Suction wand",
    "operating_radius_ft": "Operating radius",
    "bag_capacity": "Bag capacity",
    "cleaning_width_in": "Cleaning width",
    "dimensions": "Dimensions",
    "voltage_v": "Voltage",
    "power_configuration": "Corded or cordless",
    "power_plug": "Power plug",
    "assembly": "Initial assembly",
    "accessory_storage": "Accessory storage",
    "hose_type": "Hose design",
    "filtration": "Filtration",
    "battery": "Battery",
    "runtime_min": "Runtime",
    "hose_diameter": "Hose diameter",
    "charge_time_h": "Charge time",
    "air_watts": "Air watts",
    "coverage_sqft": "Rated coverage",
    "tubing_diameter_in": "Tubing diameter",
    "inlet_hose_length_ft": "Inlet hose length",
    "dirt_capacity_gal": "Dirt capacity",
    "motor_stages": "Motor stages",
    "tank_capacity_gal": "Tank capacity",
    "peak_hp": "Peak HP (as stated)",
    "hose_length_ft": "Hose length",
    "blower": "Blower",
    "filter_types": "Filter types",
    "dust_class": "Dust class",
    "sealed_pressure": "Sealed pressure",
    "suction_kpa": "Rated suction",
    "mounting": "Mounting",
    "airflow_ls": "Airflow",
    "battery_wh": "Battery energy",
    "heated_airflow_c": "Heated airflow temperature",
    "suction_inlet_width_mm": "Suction inlet width",
    "light_source": "Light source",
    "dust_cup_design": "Dust cup design",
    "mattress_sensor": "Mattress vacuum sensor",
    "ultrasonic_feature": "Ultrasound",
    "low_gear_suction_kpa": "Suction in low gear",
    "peak_suction_kpa": "Maximum suction",
    "handheld_functions": "Handheld functions",
    "dustpan_capacity_l": "Nominal dustpan capacity",
    "dustpan_capacity_min_l": "Minimum stated dustpan capacity",
    "dry_pickup_materials": "Dry pickup examples",
    "downward_force_n": "Downward force",
    "roller_spray_holes": "Roller spray holes",
    "water_adjustment_levels": "Water level settings",
    "self_cleaning": "Self-cleaning",
    "dirt_response": "Automatic adjustments by dirt level",
    "dirt_indicator": "Dirt indicator",
    "area_per_charge_sqft": "Cleaning area per charge",
    "voice_notifications": "Voice notifications",
    "pickup_materials": "What it picks up",
    "combined_cleaning": "Combined cleaning",
    "hood": "Hood",
    "brush_roll_design": "Brush roll design",
    "handle_design": "Handle",
    "cord_design": "Cord design",
    "floor_guards": "Floor and baseboard protection",
    "edge_cleaning_side": "Edge cleaning side",
    "bin_capacity": "Bin capacity",
    "control_method": "Control method",
    "scheduled_cleaning": "Scheduled cleaning",
    "selective_room_cleaning": "Room selection on map",
    "virtual_wall_limit": "Maximum virtual walls",
    "cleaning_modes": "Cleaning modes",
    "suction_levels": "Suction levels",
    "wifi_band": "Wi-Fi band",
    "mapping": "Mapping",
    "obstacle_avoidance": "Obstacle avoidance",
    "path_adjustment": "Automatic path adjustment",
    "cliff_sensors": "Drop detection",
    "carpet_detection": "Carpet detection",
    "robot_brush_features": "Brush features",
    "suction_inlet": "Robot suction inlet",
    "dock": "Dock",
    "suction_pa": "Suction",
    "high_pile_rug_avoid_above_mm": "Avoid high-pile rugs thicker than",
    "threshold_crossing_mm": "Threshold crossing (up to)",
    "robot_body_height_mm": "Robot body height",
    "robot_body_diameter_in": "Robot body diameter",
    "window_grip_lab_max_pa": "Window grip (maximum fan suction in lab tests)",
    "window_area_per_fill_lab": "Window area per tank in lab tests",
    "edge_sensor_response_lab": "Edge sensor response in lab tests",
    "voice_notification_languages": "Spoken status updates",
    "window_protection_system": "Window protection system",
    "window_edge_mode": "Window edge cleaning",
    "direct_connection": "Direct connection",
    "mopping": "Mopping",
    "mop_cleaning": "Mop cleaning",
    "vacuum_only_wood_tile_min": "Vacuum-only runtime on wood or tile",
    "vacuum_mop_standard_water_min": "Vacuum and mop runtime at standard water output",
    "water_tank_capacity": "Water tank",
    "steam_temp": "Steam temperature",
    "heat_up_time": "Heat-up time",
    "steam_indicator": "Steam readiness indicator",
    "steam_lock": "Steam button lock",
    "boiler_capacity": "Boiler capacity",
    "clean_tank_capacity": "Clean tank",
    "dirty_tank_capacity": "Dirty tank",
    "solution_tank": "Solution tank",
    "recovery_tank": "Recovery tank",
    "cleaning_path": "Cleaning path",
    "squeegee_width": "Squeegee width",
    "battery_system": "Battery system",
    "brush_deck": "Brush deck",
    "brush_rpm": "Brush speed",
    "productivity": "Productivity",
    "run_time_h": "Run time",
    "dust_cup_capacity": "Dust cup capacity",
    "width_in": "Width (as stated)",
    "height_in": "Height (as stated)",
    "depth_in": "Depth (as stated)",
}

# Plain-language labels and one-line explanations for machine types (editorial wording, not claims).
TYPE_INFO = {
    "ash_vacuum": ("Ash vacuums", "Vacuums designed to collect cold ash."),
    "backpack": ("Backpack vacuums", "Worn on the back with a harness; mostly commercial janitorial use."),
    "canister": ("Canister vacuums", "A motor body on wheels with a hose and wand; often with a separate power nozzle for carpet."),
    "carpet_cleaner": ("Carpet cleaners", "Machines that wash or deep-clean carpet and upholstery: spot cleaners, upright extractors, and dry-compound or encapsulation machines. Not dry vacuums."),
    "central": ("Central vacuums", "A power unit installed in a garage or basement, connected to wall inlets through in-wall tubing."),
    "floor_scrubber": ("Floor scrubbers", "Walk-behind or ride-on machines that scrub hard floors and pick up the dirty water."),
    "handheld": ("Handheld vacuums", "Small vacuums used in one hand, including mattress and upholstery units."),
    "mattress_vacuum": ("Mattress vacuums", "Dedicated vacuums for cleaning mattresses and bedding."),
    "power_head": ("Power heads", "Motorised floor heads sold as separate products."),
    "robot": ("Cleaning robots", "Robot vacuums, vacuum and mop combinations, and window cleaning robots."),
    "steam_mop": ("Steam mops and cleaners", "Machines that heat water to clean surfaces with steam, including mops, handheld units and canister steam cleaners."),
    "stick": ("Stick vacuums", "Lightweight stick vacuums, mostly cordless."),
    "sweeper": ("Sweepers", "Carpet sweepers and electric sweeper-vacs."),
    "upright": ("Upright vacuums", "Uprights where the motor, brush and bag or bin are one unit you push. Machines sold for commercial or contract cleaning are listed under their own subtype."),
    "vacuum_dustpan": ("Vacuum dustpans", "Stationary vacuums that collect debris swept toward the inlet with a broom."),
    "wet_clean": ("Wet floor cleaners", "Hard-floor machines that vacuum and wash at the same time."),
    "wet_dry": ("Wet/dry and shop vacuums", "Drum, portable and cordless tool vacuums that pick up liquids as well as dry debris."),
}
SUBTYPE_LABEL = {
    "crb": "Counter-rotating brush (CRB) machines", "portable_spot": "Portable spot cleaners",
    "upright_extractor": "Upright carpet extractors", "box_extractor": "Box extractors", "truckmount": "Truckmounts",
    "power_brush": "Dry-compound power brushes", "roller": "Roller-type carpet cleaners", "rotary": "Rotary machines",
    "attachment": "Attachments", "wet_dry_hard_floor": "Wet/dry hard-floor cleaners", "robot_vacuum_mop": "Robot vacuum + mop",
    "robot_vacuum": "Robot vacuums", "cordless_tool": "Cordless tool vacuums", "drum": "Drum (shop) vacuums",
    "portable": "Portable wet/dry vacuums", "mattress": "Mattress / upholstery vacuums", "window_vac": "Window vacuums",
    "handheld_steamer": "Handheld steamers", "manual_carpet_sweeper": "Manual carpet sweepers",
    "vacuum_sweeper": "Electric sweeper-vacs", "steam_mop": "Steam mops",
    "commercial": "Commercial uprights", "wide_area": "Wide-area commercial uprights",
}
STATUS_INFO = {
    "full": "Full: sourced specs plus at least 3 distinct OEM part numbers and maintenance or troubleshooting.",
    "partial": "Partial: some sourced facts, but specs or parts are incomplete.",
    "stub": "Stub: identity only; few or no sourced specs yet.",
}
METHOD_INFO = {
    "water_rinse_extraction": "Water-rinse extraction (spray solution, then vacuum it back up)",
    "encapsulation": "Encapsulation (low-moisture polymer that dries to a crystal and is vacuumed away)",
    "dry_compound": "Dry compound (damp powder brushed in, then vacuumed)",
    "dry_foam": "Dry foam shampoo", "bonnet": "Bonnet / pad cleaning", "rotary_shampoo": "Rotary shampoo",
    "steam": "Steam", "scrub_dry": "Scrub and squeegee dry", "wet_dry_pickup": "Wet/dry pickup",
    "dry_vacuum": "Dry vacuuming", "roller_extraction": "Roller extraction",
}


UNKNOWN_TYPE = "unknown"  # Tier C known-number rows whose source names the model but not the machine type
UNKNOWN_LABEL = "Type not yet recorded"


def type_label(t: str) -> str:
    if t == UNKNOWN_TYPE: return UNKNOWN_LABEL
    return TYPE_INFO.get(t, (words(t).title(), ""))[0]


def type_singular(t: str) -> str:
    if t == UNKNOWN_TYPE: return UNKNOWN_LABEL.lower()
    return {"wet_dry": "wet/dry vacuum", "wet_clean": "wet floor cleaner", "carpet_cleaner": "carpet cleaner",
            "power_head": "power head", "steam_mop": "steam mop",
            "floor_scrubber": "floor scrubber"}.get(t, words(t))


def subtype_label(st: str) -> str:
    return SUBTYPE_LABEL.get(st, words(st).capitalize())


def subtype_singular(st: str) -> str:
    lab = subtype_label(st)
    if lab.endswith(("brushes")): return lab[:-2]
    return lab[:-1] if lab.endswith("s") else lab


def strip_tags(s: str) -> str:
    import re as _re
    return " ".join(html.unescape(_re.sub(r"<[^>]+>", " ", s or "")).split())

BRAND_LABEL = {
    "powersmith": "PowerSmith",
    "yeedi": "yeedi", "lefant": "Lefant", "proscenic": "Proscenic", "levoit": "Levoit", "mova": "MOVA",
    "bissell": "BISSELL", "bosch": "Bosch", "dewalt": "DeWALT", "dreame": "Dreame",
    "dyson": "Dyson", "ecovacs": "Ecovacs", "electrolux": "Electrolux", "eufy": "eufy",
    "eureka": "Eureka", "irobot": "iRobot", "ilife": "ILIFE", "karcher": "Kärcher", "rugdoctor": "Rug Doctor", "host": "HOST", "kenmore": "Kenmore",
    "filterqueen": "FilterQueen", "simplicity": "Simplicity", "kirby": "Kirby", "lindhaus": "Lindhaus", "midea": "Midea", "miele": "Miele",
    "eyevac": "EyeVac", "jigoo": "JIGOO", "mcculloch": "McCulloch", "xenonlab": "XenonLab",
    "kitchenaid": "KitchenAid", "milwaukee": "Milwaukee", "minuteman": "Minuteman", "monsga": "MONSGA", "narwal": "Narwal",
    "nilfisk": "Nilfisk", "nutone": "NuTone", "oreck": "Oreck", "panasonic": "Panasonic",
    "proteam": "ProTeam", "powrflite": "Powr-Flite", "carpetpro": "Carpet Pro",
    "rainbow": "Rainbow", "riccar": "Riccar", "roborock": "Roborock", "roidmi": "ROIDMI", "samsung": "Samsung",
    "sebo": "SEBO", "seesii": "Seesii", "shark": "Shark", "shopvac": "Shop-Vac", "snowjoe": "Snow Joe", "tennant": "Tennant",
    "vacuflo": "VACUFLO", "dupray": "Dupray", "vorwerk": "Vorwerk", "workshop": "WORKSHOP", "xiaomi": "Xiaomi",
    "hoover": "Hoover", "dirtdevil": "Dirt Devil", "blackanddecker": "BLACK+DECKER", "lg": "LG",
    "ridgid": "RIDGID", "craftsman": "Craftsman", "rowenta": "Rowenta", "brookstone": "Brookstone", "wagner": "Wagner",
    "lysol": "Lysol", "h2o": "H2O", "tristar": "Tristar", "euroflex": "Euroflex", "swiffer": "Swiffer", "filterqueen": "FilterQueen",
    "sunvac": "Sun Vac", "prosweep": "ProSweep",
}

NAV = [
    ("index.html", "Home"),
    ("brands/index.html", "Brands"),
    ("categories/index.html", "Types"),
    ("history.html", "History"),
    ("parts.html", "Parts"),
    ("compare.html", "Compare"),
    ("fittings.html", "Fittings"),
    ("about.html", "About"),
    ("search.html", "Search"),
]

# MediaWiki-style sidebar (all targets are real pages)
SIDEBAR = [
    ("Navigation", [("index.html", "Main page"), ("brands/index.html", "Brands"), ("categories/index.html", "Machine types"),
                    ("all.html", "All pages"), ("history.html", "History"), ("videos.html", "Videos"), ("random.html", "Random page"),
                    ("changelog.html", "Recent changes")]),
    ("Reference", [("parts.html", "Parts finder"), ("consumables/index.html", "Bags, belts and filters"), ("find.html", "Identify a machine"),
                   ("guides/index.html", "Troubleshooting"), ("compare.html", "Compare"), ("compare/index.html", "Comparisons"), ("fittings.html", "Fittings"),
                   ("recalls.html", "Safety recalls"), ("glossary.html", "Glossary")]),
    ("Index", [("manufacturers/index.html", "Companies"), ("tech/index.html", "Technologies"), ("bags/index.html", "Bag types"),
               ("chemicals/index.html", "Chemicals"), ("known/index.html", "Known model numbers"), ("unverified.html", "Unverified values")]),
    ("About", [("about.html", "About this wiki"), ("methodology.html", "Method and tiers"), ("legal.html", "Legal notes"),
               ("takedown.html", "Rights requests")]),
]

_REF_RE = re.compile(r"\x01REF:(.*?)\x02(.*?)(?:\x04(\d+))?\x03", re.S)


def _slug_id(text: str) -> str:
    t = re.sub(r"[^a-z0-9]+", "-", strip_tags(text).lower()).strip("-")
    return t or "section"


PAGE_DIR = {
    "model": "models",
    "family": "families",
    "manufacturer": "manufacturers",
    "history_event": "history",
    "tech_milestone": "tech",
    "chemical": "chemicals",
    "bag_type": "bags",
    "brand": "brands",
    "category": "categories",
    "spec_cluster": "clusters",
}


def h(x) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def qfrag(q) -> str:
    """escaped quote text with ellipses where the stored quote is a cut fragment"""
    q = str(q or "").strip()
    out = h(q)
    if q and not q[0].isupper() and not q[0].isdigit() and q[0] not in "“\"(": out = "…" + out
    if q and q[-1] not in ".!?;:)”\"": out += "…"
    return out


def count_label(n: int, singular: str, plural: str | None = None) -> str:
    label = singular if n == 1 else (plural or singular + "s")
    return f"{n} {label}"


def words(s: str) -> str:
    return (s or "").replace("_", " ")


def brand_name(bid: str) -> str:
    return BRAND_LABEL.get(bid, (bid or "").replace("-", " ").title())


def spec_label(key: str) -> str:
    return SPEC_LABELS.get(key, words(key).title())


def is_claim(o) -> bool:
    return isinstance(o, dict) and "src" in o and "quote" in o and "v" in o


def is_ref(o) -> bool:
    return isinstance(o, dict) and "src" in o and "quote" in o and "v" not in o


def is_listed(o) -> bool:
    return isinstance(o, dict) and o.get("provenance") == "seller_listing_unverified"


def rel(here: str, target: str) -> str:
    return posixpath.relpath(target, start=posixpath.dirname(here) or ".")


def page_path(kind: str, ident: str) -> str:
    return f"{PAGE_DIR[kind]}/{ident}.html"


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, list):
        return [jsonable(v) for v in o]
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    return str(o)


def walk_nodes(o, path=""):
    if isinstance(o, dict):
        if "src" in o and "quote" in o:
            yield path, o, ("claim" if "v" in o else "ref")
            return
        for k, v in o.items():
            p = f"{path}.{k}" if path else str(k)
            yield from walk_nodes(v, p)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from walk_nodes(v, f"{path}[{i}]")


def nonempty_list(x):
    return [i for i in (x or []) if i]


GLOSS_KEYS = {k: k for k in ("motor_power_w", "motor_current_a", "airflow_cfm", "water_lift_in", "air_watts", "cleaning_width_in", "cord_length_ft", "bag_capacity", "filtration", "runtime_min", "sound_dba", "brush_rpm", "solution_tank", "dust_class", "mapping")}
GLOSS_KEYS.update({"airflow_ls": "airflow_cfm", "sealed_pressure": "water_lift_in", "cleaning_path": "cleaning_width_in", "operating_radius_ft": "cord_length_ft",
                   "dust_cup_capacity": "bag_capacity", "bin_capacity": "bag_capacity", "charge_time_h": "runtime_min", "recovery_tank": "solution_tank", "dirty_tank_capacity": "solution_tank", "brush_motor_w": "motor_power_w"})


def merge_specs(own, fam, inherit: bool):
    out = {}
    if inherit:
        for k, v in (fam or {}).items():
            if v:
                out[k] = v
    for k, v in (own or {}).items():
        if v:
            out[k] = v
    return out


def has_specs(specs) -> bool:
    """True when a (merged) spec dict has a value to show. When this is False,
    features.thin_page keeps that page out of search and the sitemap."""
    return any((specs or {}).values())


def merge_list(own, fam, inherit: bool):
    own_l = nonempty_list(own)
    if own_l:
        return own_l, False
    if inherit:
        fam_l = nonempty_list(fam)
        if fam_l:
            return fam_l, True
    return own_l, False


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------

def load_yaml(path: Path):
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_wiki():
    import sources as source_registry
    import source_copies
    sources = source_registry.load_sources(ROOT)
    status = source_copies.read(ROOT)
    source_copies.mark(sources, status)
    auto_sources = set(source_registry.load_auto(ROOT))
    docs = []
    for path in sorted(DATA.rglob("*.yaml")):
        if path.name in ("sources.yaml", "source-archives.yaml") or "sources-auto" in path.parts or "sources" in path.parts:
            continue
        docs.append((str(path.relative_to(ROOT)), source_copies.visible(load_yaml(path), status)))
    wiki = {
        "sources": sources,
        "auto_sources": auto_sources,
        "docs": docs,
        "by_kind": collections.defaultdict(dict),
        "models": {},
        "families": {},
        "manufacturers": {},
        "events": {},
        "tech": {},
        "chemicals": {},
        "bags": {},
        "clusters": {},
        "lineage": [],
        "timeline": None,
        "chart": None,
        "unrendered": [],
        "unknown_specs": set(),
        "recalls": {},
        "part_listings": {},
        "archives": (load_yaml(DATA / "source-archives.yaml") or {}) if (DATA / "source-archives.yaml").exists() else {},
        "images": collections.defaultdict(list),  # (target_kind, target) -> [image]
        "videos": collections.defaultdict(list),  # (target_kind, target) -> [video]; external links only (data/videos/)
        "known": {},  # Tier C: model number + source only; listed on known/ pages, never in browse/search-facing nav
    }
    for rel_path, d in docs:
        if not isinstance(d, dict) or not d.get("kind"):
            wiki["unrendered"].append((rel_path, "(document missing kind)"))
            continue
        kind = d["kind"]
        ident = d.get("id")
        known = RENDERED_KEYS.get(kind)
        if known is None:
            wiki["unrendered"].append((rel_path, f"unknown kind {kind}"))
        else:
            extra = sorted(set(d) - known)
            for k in extra:
                wiki["unrendered"].append((rel_path, k))
        if kind == "fitting_chart":
            wiki["chart"] = d
            continue
        if kind == "timeline":
            wiki["timeline"] = d
            wiki["by_kind"][kind][ident] = d
            continue
        if ident:
            wiki["by_kind"][kind][ident] = d
        if kind == "model" and d.get("type") == "unknown" and d.get("tier") != "C":
            raise SystemExit(f"{ident}: type unknown is only allowed on tier C known-number rows")
        if kind == "model" and d.get("tier") == "C":
            wiki["known"][ident] = d
        elif kind == "model":
            wiki["models"][ident] = d
        elif kind == "family":
            wiki["families"][ident] = d
        elif kind == "manufacturer":
            wiki["manufacturers"][ident] = d
        elif kind == "history_event":
            wiki["events"][ident] = d
        elif kind == "tech_milestone":
            wiki["tech"][ident] = d
        elif kind == "chemical":
            wiki["chemicals"][ident] = d
        elif kind == "bag_type":
            wiki["bags"][ident] = d
        elif kind == "spec_cluster":
            wiki["clusters"][ident] = d
        elif kind == "lineage_set":
            wiki["lineage"].extend(d.get("edges") or [])
        elif kind == "recall":
            wiki["recalls"][ident] = d
        elif kind == "part_listings":
            wiki["part_listings"][ident] = d
        elif kind == "image_set":
            ims = d.get("images") or []
            if LAUNCH_MODE != "demo":  # public image mode: unlicensed demo placeholders never enter the build
                ims = [im for im in ims if im.get("license") != "unlicensed-demo" and im.get("kind") != "demo_web"]
            wiki["images"][(d.get("target_kind"), d.get("target"))].extend(ims)
        elif kind == "video_set":
            wiki["videos"][(d.get("target_kind"), d.get("target"))].extend(d.get("videos") or [])
    for d in [*wiki["families"].values(), *wiki["models"].values()]:
        d["status"] = page_status.earned_status(d, wiki["families"].get(d.get("family")))
    wiki["edges_from"] = collections.defaultdict(list)
    wiki["edges_to"] = collections.defaultdict(list)
    for e in wiki["lineage"]:
        wiki["edges_from"][e.get("from")].append(e)
        wiki["edges_to"][e.get("to")].append(e)
    wiki["brands"] = sorted({
        d.get("brand") for d in list(wiki["models"].values()) + list(wiki["families"].values())
        + list(wiki["chemicals"].values()) + list(wiki["bags"].values()) if d.get("brand")
    })
    wiki["categories"] = sorted({m.get("type") for m in wiki["models"].values() if m.get("type") and m.get("type") != UNKNOWN_TYPE})  # 'unknown' is never a real type
    wiki["bag_users"] = collections.defaultdict(list)
    for d in list(wiki["models"].values()) + list(wiki["families"].values()):
        for c in d.get("consumables") or []:
            if c.get("bag_type"):
                wiki["bag_users"][c["bag_type"]].append(d)
    wiki["fittings"] = {f["id"]: f for f in (wiki["chart"] or {}).get("fittings") or [] if f.get("id")}
    for d in list(wiki["models"].values()) + list(wiki["families"].values()):
        for k in (d.get("specs") or {}):
            if k not in SPEC_LABELS:
                wiki["unknown_specs"].add(k)
    return wiki


FAMILY_MERGE = {  # family -> family it is shown as part of (review: two Complete C3 family pages for one range)
    "miele-complete-c3-sgne0": "miele-complete-c3",
}
_FAMILY_NOTE_RE = re.compile(r"\s*\((?:owner's manual|owner's guides|model-number group|no operating instructions linked yet|manual [0-9-]+)\)", re.I)
_LIST_KEYS = ("consumables", "parts", "attachments", "issues", "maintenance", "cleaning_methods", "converts_with")


def family_display_name(f: dict) -> str:
    """Page name for a family: internal notes ("(owner's manual)", "(model-number group)") removed, brand added when
    the stored name lacks it ("Classic C1" -> "Miele Classic C1"). The YAML keeps the generator's name."""
    n = _FAMILY_NOTE_RE.sub("", f.get("name") or f.get("id") or "").strip()
    n = re.sub(r"\b([A-Z]{4,})TM\b", r"\1", n).replace("\u2122", "").replace("\u00ae", "")
    w = n.split()
    if len(w) > 1 and w[0].lower() == w[1].lower():
        n = " ".join(w[1:])
    bn = brand_name(f.get("brand")) if f.get("brand") else ""
    if bn and not n.lower().startswith(bn.lower()) and not n.lower().startswith(str(f.get("brand")).lower()):
        n = f"{bn} {n}"
    return n


_GENERIC_TAIL = {"vacuum", "vacuums", "cleaner", "cleaners", "cordless", "corded", "bagless", "bagged", "upright", "canister",
                 "stick", "handheld", "hand", "lightweight", "powerful", "multisurface", "multi-surface", "hepa", "filter",
                 "washable", "2-in-1", "3-in-1", "new", "deep-clean", "portable", "cyclone"}
_NOUN_BEFORE = {"carpet", "steam", "spot", "floor", "upholstery", "surface", "robot", "dry", "wet/dry", "mop", "pool", "shop"}
_MODEL_NOTE_RE = re.compile(r"\s*\((?:[^)]*\bmanual\b[^)]*|\d\d \d\d \d\d)\)", re.I)


def model_display_name(m: dict) -> str:
    """Page name for a model, site only (the YAML keeps the stored name, which is shown under the title when it
    differs): retail-title padding cut to "Brand Line Model". Words are only ever removed, never added, except the
    model's own model number, which is re-appended at the end when it was there before."""
    raw = (m.get("name") or m.get("id") or "").strip()
    n = _MODEL_NOTE_RE.sub("", raw)
    n = re.sub(r"\b([A-Z]{4,})TM\b", r"\1", n).replace("\u2122", "").replace("\u00ae", "")
    w = n.split()
    if len(w) > 1 and w[0].lower() == w[1].lower():
        n = " ".join(w[1:])
    mn = m.get("model_number")
    mn = str(mn.get("v") if isinstance(mn, dict) else mn or "").strip()
    tail = ""
    if mn and n.upper().endswith(mn.upper()) and len(n) > len(mn):
        n, tail = n[: -len(mn)].rstrip(" ,-–"), n[-len(mn):]
    if tail:   # packaging/colour asides on retail titles: "(Tool Only)", "(WHITE)"; asides with numbers are kept
        n = re.sub(r"\s*\([^)0-9]*\)", "", n)
    if "(" not in n:
        n = re.split(r",|:|\s[-–]\s|\sfor\s|\swith\s|\sWith\s|\sin\s(?=[A-Z])(?!One\b)", n)[0].strip()
    w = n.split()
    bn = brand_name(m.get("brand")) if m.get("brand") else ""
    keep = 1 if bn and w and w[0].lower() == bn.split()[0].lower() else 0
    while len(w) > keep and (w[-1].lower().strip("*") in _GENERIC_TAIL or (tail and re.fullmatch(r"\d+(?:\.\d+)?V", w[-1]))):
        if w[-1].lower() in ("vacuum", "cleaner") and len(w) > 1 and w[-2].lower() in _NOUN_BEFORE:
            break   # "Carpet Cleaner", "Robot Vacuum", "Wet Dry Vacuum" name the machine; keep them
        w.pop()
    n = " ".join(w)

    def _join(n, add):   # never repeat words the name already ends with: "Dyson V8" + "V8 Cyclone" -> "Dyson V8 Cyclone"
        nw, aw = n.split(), add.split()
        for k in range(min(len(nw), len(aw)), 0, -1):
            if [x.lower() for x in nw[-k:]] == [x.lower() for x in aw[:k]]:
                return " ".join(nw + aw[k:])
        return f"{n} {add}"
    if tail and tail.upper() not in n.upper():
        n = _join(n, tail)
    elif mn and mn.upper() not in n.upper() and mn.upper() in raw.upper():
        n = _join(n, mn)
    return n.strip() or raw


def fold_families(wiki: dict) -> None:
    """Site-only regrouping (data/ is unchanged, so validation still checks every family claim):
    * a family with a single model page is folded into that model: the model shows what it inherited, the family page
      is not written, and links to the family go to the model;
    * FAMILY_MERGE families are folded the same way and their model is listed under the target family;
    * family names are cleaned for display (family_display_name)."""
    members = collections.defaultdict(list)
    for m in wiki["models"].values():
        if m.get("family"):
            members[m["family"]].append(m["id"])
    folded = {}
    for fid, fam in list(wiki["families"].items()):
        ids = sorted(set(members.get(fid, [])) | {x for x in fam.get("models") or [] if x in wiki["models"]})
        fam["models"] = [x for x in (fam.get("models") or []) if x in ids] + [x for x in ids if x not in (fam.get("models") or [])]
        if len(ids) != 1:
            continue
        m = wiki["models"][ids[0]]
        if m.get("inherit_from_family"):
            for k in _LIST_KEYS:
                if not nonempty_list(m.get(k)) and nonempty_list(fam.get(k)):
                    m[k] = fam[k]
            m["specs"] = merge_specs(m.get("specs"), fam.get("specs"), True)
            for k in ("fit", "years"):
                if not m.get(k) and fam.get(k):
                    m[k] = fam[k]
            m["inherit_from_family"] = False
        m["sources"] = list(dict.fromkeys(list(m.get("sources") or []) + list(fam.get("sources") or [])))
        for key in ("images", "videos"):
            moved = wiki[key].pop(("family", fid), [])
            have = {repr(x) for x in wiki[key].get(("model", m["id"]), [])}
            wiki[key][("model", m["id"])].extend(x for x in moved if repr(x) not in have)
        target = FAMILY_MERGE.get(fid)
        if target and target in wiki["families"]:
            m["family"] = target
            tf = wiki["families"][target]
            tf["models"] = list(tf.get("models") or []) + [m["id"]]
            tf["name"] = re.sub(r"\s*\([^)]*\)$", "", tf.get("name") or target)   # its code list no longer covers every member
            tf["covered_model_numbers"] = list(tf.get("covered_model_numbers") or []) + list(fam.get("covered_model_numbers") or [])
            tf["sources"] = list(dict.fromkeys(list(tf.get("sources") or []) + list(fam.get("covered_model_numbers") and fam.get("sources") or [])))
        else:
            m.pop("family", None)
        m["_folded_family"] = fid
        folded[fid] = m["id"]
        del wiki["families"][fid]
    wiki["folded_families"] = folded
    for f in wiki["families"].values():
        f["name"] = family_display_name(f)
    names = collections.Counter()
    for m in wiki["models"].values():
        m["_display"] = model_display_name(m)
        names[(m.get("brand"), m["_display"].lower())] += 1
    for m in wiki["models"].values():   # never let the cleanup make two pages share a title
        if names[(m.get("brand"), m["_display"].lower())] == 1 and m["_display"] != m.get("name"):
            m["_listed_as"] = m["name"]
            m["name"] = m["_display"]
    # lineage edges that started or ended at a folded family now point at its model
    seen, edges = set(), []
    for e in wiki["lineage"]:
        e = dict(e, **{k: folded.get(e.get(k), e.get(k)) for k in ("from", "to")})
        key = (e.get("from"), e.get("to"), e.get("rel") or e.get("type"))
        if e.get("from") == e.get("to") or key in seen:
            continue
        seen.add(key)
        edges.append(e)
    wiki["lineage"] = edges
    wiki["edges_from"] = collections.defaultdict(list)
    wiki["edges_to"] = collections.defaultdict(list)
    for e in edges:
        wiki["edges_from"][e.get("from")].append(e)
        wiki["edges_to"][e.get("to")].append(e)
    wiki["bag_users"] = collections.defaultdict(list)
    for d in list(wiki["models"].values()) + list(wiki["families"].values()):
        for c in d.get("consumables") or []:
            if c.get("bag_type"):
                wiki["bag_users"][c["bag_type"]].append(d)


# ---------------------------------------------------------------------------
# Schema-only validation (no cache, no quote matching)
# ---------------------------------------------------------------------------

def _check_node_shape(path, node, kind, errors, sources):
    if kind == "claim":
        for k in CLAIM_REQUIRED:
            if k not in node:
                errors.append(f"{path}: claim missing {k}")
        if node.get("src") and node["src"] not in sources:
            errors.append(f"{path}: unknown source {node.get('src')}")
    elif kind == "ref":
        for k in REF_REQUIRED:
            if k not in node:
                errors.append(f"{path}: ref missing {k}")
        if node.get("src") and node["src"] not in sources:
            errors.append(f"{path}: unknown source {node.get('src')}")
    if is_listed(node):
        for k in LISTED_REQUIRED:
            if k not in node:
                errors.append(f"{path}: seller-claimed value missing {k}")


def validate_schema(wiki, use_jsonschema=True) -> list[str]:
    errors = []
    sources = wiki["sources"]
    for sid, s in sources.items():
        if not isinstance(s, dict):
            errors.append(f"SOURCE {sid}: not a mapping")
            continue
        for k in SOURCE_REQUIRED:
            if k not in s:
                errors.append(f"SOURCE {sid}: missing {k}")
        if s.get("url") and not re.match(r"https?://[^\s/]", str(s["url"])):  # also checked when jsonschema is missing
            errors.append(f"SOURCE {sid}: url is not a web address: {str(s['url'])[:80]}")
    seen = {}
    for rel_path, d in wiki["docs"]:
        if not isinstance(d, dict):
            errors.append(f"{rel_path}: not a mapping")
            continue
        kind = d.get("kind")
        if kind not in REQUIRED:
            errors.append(f"{rel_path}: unknown kind {kind}")
            continue
        for k in REQUIRED[kind]:
            if k not in d:
                errors.append(f"{rel_path}: missing required field {k}")
        ident = d.get("id")
        if ident:
            key = (kind, ident)
            if key in seen:
                errors.append(f"{rel_path}: duplicate {kind} id {ident} (also {seen[key]})")
            seen[key] = rel_path
        for npath, node, nk in walk_nodes(d):
            _check_node_shape(f"{rel_path}:{npath}", node, nk, errors, sources)
    if use_jsonschema:
        try:
            import jsonschema
        except ImportError:
            return errors
        schema = load_yaml(SCHEMA)
        def validator_for(kind):
            s = dict(schema)
            s.pop("oneOf", None)
            s["$ref"] = "#/$defs/" + kind
            return jsonschema.Draft202012Validator(s)
        kind_def = {
            "family": "family", "model": "model", "bag_type": "bag_type",
            "fitting_chart": "fitting_chart", "spec_cluster": "spec_cluster",
            "history_event": "history_event", "manufacturer": "manufacturer",
            "tech_milestone": "tech_milestone", "lineage_set": "lineage_set",
            "timeline": "timeline", "chemical": "chemical", "recall": "recall", "part_listings": "part_listings", "image_set": "image_set", "video_set": "video_set",
        }
        validators = {k: validator_for(v) for k, v in kind_def.items()}
        src_validator = jsonschema.Draft202012Validator(
            {**{k: v for k, v in schema.items() if k != "oneOf"}, "$ref": "#/$defs/source"}
        )
        for sid, s in sources.items():
            if isinstance(s, dict):
                for e in src_validator.iter_errors(s):
                    errors.append(f"SOURCE {sid}: {e.message}")
        for rel_path, d in wiki["docs"]:
            kind = (d or {}).get("kind")
            if kind not in validators:
                continue
            for e in validators[kind].iter_errors(d):
                p = "/".join(map(str, e.path))
                errors.append(f"{rel_path}: {p}: {e.message[:200]}")
    return errors


# ---------------------------------------------------------------------------
# HTML helpers
# ---------------------------------------------------------------------------

SAFE_SCHEMES = {"http", "https", "mailto"}
_LINK_SCHEME = re.compile(r"""\b(?:href|src|srcset|action|formaction|poster)\s*=\s*["']([^"'/?#:]*):""", re.I)


def unsafe_links(html_s: str) -> list[str]:
    """Schemes other than http, https and mailto in a page's links (javascript:, data: ...). Record links come from
    contributors, and escaping alone does not stop them. Browsers ignore spaces and control characters in a scheme."""
    html_s = html_s.replace('<link rel="icon" href="data:image/svg+xml,', "")  # our own tab icon; escaped text cannot match this
    found = {re.sub(r"[\x00-\x20]", "", html.unescape(m)).lower() for m in _LINK_SCHEME.findall(html_s)}
    return sorted(found - SAFE_SCHEMES)


class Html:
    def __init__(self, wiki, out: Path):
        self.wiki = wiki
        self.out = out
        self.pages_written = 0
        self.written = []
        self.unrendered = list(wiki["unrendered"])
        self.link_recalls()
        self.part_fits = collections.defaultdict(list)  # model id -> [(listing doc, item, fit)]
        for pl in self.wiki["part_listings"].values():
            for it in pl.get("items") or []:
                for f in it.get("fits") or []:
                    if "model" in f:
                        self.part_fits[f["model"]].append((pl, it, f))

    def href(self, here: str, kind: str, ident: str) -> str:
        if not ident:
            return ""
        if kind == "fitting":
            return rel(here, "fittings.html") + "#" + ident
        if kind in PAGE_DIR:
            target = page_path(kind, ident)
            if kind == "model" and ident not in self.wiki["models"]:
                return h(ident)
            return rel(here, target)
        return h(ident)

    def a(self, here: str, kind: str, ident: str, label=None) -> str:
        if not ident:
            return ""
        exists = True
        if kind == "model":
            exists = ident in self.wiki["models"]
        elif kind == "family":
            if ident in self.wiki.get("folded_families", {}):   # single-model family: its page is the model page
                return self.a(here, "model", self.wiki["folded_families"][ident], label)
            exists = ident in self.wiki["families"]
        elif kind == "manufacturer":
            exists = ident in self.wiki["manufacturers"]
        elif kind == "history_event":
            exists = ident in self.wiki["events"]
        elif kind == "tech_milestone":
            exists = ident in self.wiki["tech"]
        elif kind == "chemical":
            exists = ident in self.wiki["chemicals"]
        elif kind == "bag_type":
            exists = ident in self.wiki["bags"]
        elif kind == "brand":
            exists = ident in self.wiki["brands"]
        elif kind == "category":
            exists = ident in self.wiki["categories"]
        elif kind == "fitting":
            exists = ident in self.wiki["fittings"]
        text = label if label is not None else ident
        if kind == "brand" and label is None:
            text = brand_name(ident)
        if kind == "model" and label is None and ident in self.wiki["models"]:
            text = self.wiki["models"][ident].get("name") or ident
        if kind == "family" and label is None and ident in self.wiki["families"]:
            text = self.wiki["families"][ident].get("name") or ident
        if kind == "manufacturer" and label is None and ident in self.wiki["manufacturers"]:
            text = self.wiki["manufacturers"][ident].get("name") or ident
        if kind == "history_event" and label is None and ident in self.wiki["events"]:
            text = self.wiki["events"][ident].get("title") or ident
        if kind == "tech_milestone" and label is None and ident in self.wiki["tech"]:
            text = self.wiki["tech"][ident].get("technology") or ident
        if kind == "chemical" and label is None and ident in self.wiki["chemicals"]:
            text = self.wiki["chemicals"][ident].get("name") or ident
        if kind == "fitting" and label is None and ident in self.wiki["fittings"]:
            text = self.wiki["fittings"][ident].get("name") or ident
        if kind == "bag_type" and label is None and ident in self.wiki["bags"]:
            bag = self.wiki["bags"][ident]
            text = bag.get("code") or ident
        if not exists:
            return f'<span class="empty">{h(text)}</span>'
        return f'<a href="{h(self.href(here, kind, ident))}">{h(text)}</a>'

    # These immutable catalogue records were titled for just one product or category.
    # Keep the original titles in the registry and the source export.
    CATALOGUE_LABELS = {
        "lefant-gap-products-json": "Lefant store catalogue (17 products)",
        "levoit-gap-products-json": "Levoit product catalogue (page 1)",
        "mova-gap-products-json": "MOVA US product catalogue",
        "tineco-ca-store-rollers-20261230": "Tineco Canada product catalogue",
    }

    def source_label(self, sid):
        s = self.wiki["sources"].get(sid) or {}
        return self.CATALOGUE_LABELS.get(sid) or s.get("title") or sid

    def source_anchor(self, sid, loc=None) -> str:
        s = self.wiki["sources"].get(sid) or {}
        title = self.source_label(sid)
        url = s.get("url")
        loc_s = f' <span class="muted">({h(loc)})</span>' if loc else ""
        st = s.get("source_type") or ""
        flag = ""
        if st == "encyclopedia_pointer":
            flag = ' <span class="badge unverified">encyclopedia pointer</span>'
        if st == "seller_listing_unverified":
            flag = ' <span class="badge seller">seller listing</span>'
        if st == "retailer_listing":
            flag = ' <span class="badge seller">retailer listing (model number only)</span>'
        if st == "manual_library":
            flag = ' <span class="badge seller">manual-library index (model name only)</span>'
        if s.get("copy_missing"):
            flag += ' <span class="copy-missing">Our saved copy is missing, so we can’t recheck this source.</span>'
        arc = (self.wiki.get("archives") or {}).get(sid) or {}
        if arc.get("archive_url"):
            ts = str(arc.get("snapshot") or "")
            when = f" {ts[:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 else ""
            flag += f' <a class="archived" href="{h(arc["archive_url"])}" rel="noopener noreferrer" title="Wayback Machine copy{h(when)}">archived copy</a>'
        if url:
            rc = (self.wiki.get("recalls") or {}).get(sid) or {}
            if "saferproducts.gov/RestWebServices" in url and str(rc.get("url") or "").startswith("https://www.cpsc.gov/"):
                # review r2: readers get the CPSC notice (remedy, phone number); the JSON API stays as the data link
                flag += f' <a class="archived" href="{h(url)}" rel="noopener noreferrer" title="Machine-readable record the wiki was built from">data (JSON)</a>'
                url = rc["url"]
            return f'<a class="src" href="{h(url)}" rel="noopener noreferrer">{h(title)}</a>{loc_s}{flag}'
        return f'<span class="src">{h(sid)}</span>{loc_s}{flag}'

    # ----------------------------------------------------------- tiers
    TIER_INFO = {"A": "Quote-checked: every value carries a short verbatim quote, nearly always from a manufacturer document, and an automated checker looked for that quote in the saved document. Some older quotes still fail the check. Most of these pages were generated by scripts from the documents; no person has reviewed them page by page.",
                 "B": "Auto-extracted from the manufacturer's own product page. Values are label/value pairs as the page printed them; not checked against a manual.",
                 "C": "Known model number only, with the page that lists it. No details."}

    @staticmethod
    def tier(m):
        return (m or {}).get("tier") or "A"

    def tier_badge(self, m):
        if self.tier(m) == "B":
            return f'<span class="badge tier-b" title="{h(self.TIER_INFO["B"])}">auto-extracted</span>'
        return ""

    def model_li(self, here, m, extra=""):
        t = self.tier(m)
        st = f'<span class="badge {h(m.get("status"))}" title="{h(STATUS_INFO.get(m.get("status"), ""))}">{h(m.get("status"))}</span>'
        return f'<li data-tier="{t}">{self.a(here, "model", m["id"])} {st}{(" " + self.tier_badge(m)) if t == "B" else ""}{extra}</li>'

    def tier_filter(self, models):
        c = collections.Counter(self.tier(m) for m in models)
        if not c.get("B"):
            return ""
        return ('<p class="tier-filter" data-tier-filter><span class="muted">Show:</span> '
                f'<label><input type="checkbox" value="A" checked> quote-checked ({c.get("A", 0)})</label> '
                f'<label><input type="checkbox" value="B" checked> auto-extracted, not checked against a manual ({c.get("B", 0)})</label></p>'
                """<script>(function(){var f=document.querySelector('[data-tier-filter]');if(!f)return;function u(){var on={};[].forEach.call(f.querySelectorAll('input'),function(i){on[i.value]=i.checked;});
[].forEach.call(document.querySelectorAll('li[data-tier]'),function(li){li.style.display=on[li.dataset.tier]?'':'none';});}f.addEventListener('change',u);u();})();</script>""")

    _ref_notes: list = []   # HTML of the quote / note behind each citation, shown in the References list

    def cite(self, sid, loc=None, note_html: str = "") -> str:
        """Placeholder for a numbered footnote; shell() numbers them per page and writes the References list
        (the cited passage - page, quote, notes - is listed there under the source, not inline)."""
        k = ""
        if note_html:
            self._ref_notes.append(note_html)
            k = f"\x04{len(self._ref_notes) - 1}"
        return f"\x01REF:{sid or ''}\x02{loc or ''}{k}\x03"

    @staticmethod
    def passage(c):
        extra = []
        if c.get("quote"):
            extra.append(f"<blockquote>{h(c['quote'])}</blockquote>")
        if c.get("derived"):
            extra.append(f'<p class="muted">Derived: {h(c["derived"])}</p>')
        if c.get("method"):
            extra.append(f'<p class="muted">Auto-extracted ({h(words(c["method"]))}) on {h(c.get("retrieved"))}.</p>')
        if c.get("note"):
            extra.append(f'<p class="muted">{h(c["note"])}</p>')
        return extra

    def claim(self, c, empty="—") -> str:
        if not c:
            return f'<span class="empty">{empty}</span>'
        seller = is_listed(c) or c.get("display_label") == "seller-claimed"
        unit = c.get("unit")
        value = features.claim_text(c.get("v"))
        val = h(value)
        if unit and not value.strip().lower().endswith(str(unit).strip().lower()):
            val += f' <span class="unit">{h(unit)}</span>'
        conf = c.get("conf") or ""
        bits = []
        if seller or c.get("display_label"):
            bits.append(f'<span class="seller-label">{h(c.get("display_label") or "seller-claimed")}</span> ')
        bits.append(f'<span class="val">{val}</span>')
        cite_at = len(bits)
        bits.append("")
        # confidence is shown only when it is a warning: "high" is the default, and auto-extracted values carry the auto badge instead
        if features.is_doubtful(c):
            bits.append(' <span class="conf conf-low" title="The source says this, but it does not fit the rest of the evidence. See the note in References.">doubtful</span>')
        elif conf and conf != "high" and not c.get("method"):
            bits.append(f' <span class="conf conf-{h(conf)}" title="Confidence: {h(conf)}">{h(conf)}</span>')
        if c.get("method"):
            bits.append(f' <span class="badge tier-b" title="{h(self.TIER_INFO["B"])}">auto</span>')
        extra = self.passage(c)
        bits[cite_at] = self.cite(c.get("src"), c.get("loc"), "".join(extra))   # quote and notes go to the References list
        cls = "claim seller" if seller else "claim"
        return f'<div class="{cls}">' + "".join(bits) + "</div>"  # block element; callers must not wrap in <p>/<span>

    def ref_list(self, refs) -> str:
        refs = nonempty_list(refs)
        if not refs:
            return ""
        items = []
        for r in refs:
            q = f' “{h(r.get("quote"))}”' if r.get("quote") else ""
            items.append(f"<li>{self.source_anchor(r.get('src'), r.get('loc'))}{q}</li>")
        return "<ul class=\"plain\">" + "".join(items) + "</ul>"

    QUALIFIED = {"weight_lb", "weight_kg", "runtime_min", "charge_time_h", "airflow_cfm", "clean_tank_capacity",
                 "dirty_tank_capacity", "bin_capacity", "dust_cup_capacity", "tank_capacity_gal", "suction_pa"}

    @classmethod
    def reading_condition(cls, key, claim):
        """Return the qualification needed to interpret a measurement, or nothing for provenance alone."""
        if key not in cls.QUALIFIED or not claim.get("note"):
            return ""
        note = re.sub(r"(?i)(?: \(as printed\)|, as printed)\.?$", "", claim["note"]).strip()
        # A line or table reference can also carry a real condition. Look for the
        # condition itself, even when the note also says where it was printed.
        words = re.sub(r"(?i)\bno mode (?:given|specified)\b", "", note)
        if re.search(r"(?i)\b(?:approx\w*|about|upper (?:bound|limit|end)|at least|doubtful|"
                     r"fill line|full unit|without accessories|one battery|var(?:y|ies)|differ|lab|instead|advertises|"
                     r"live page|same sheet says|device details list|separate (?:feature )?line (?:says|prints))\b", words):
            return note
        if key.startswith("weight_"):
            applies = (r"without|exclud\w*|alone|only|body|tool weight|ready[- ]to|operating|empty|"
                       r"with (?:a |the )?(?:cord|tube|accessories|batter\w+)|jet dual|slim led|live|"
                       r"machine plus|accessory kit|(?:single|twin|one|two)[- ]motor(?:ed)?")
        elif key in ("charge_time_h", "runtime_min"):
            applies = (r"mode|setting|speed|(?:max(?:imum)?|min(?:imum)?|normal|low) power|lo figure|low level|"
                       r"on (?:low|auto)|quiet suction|floor[- ]washing|alone|only|position|"
                       r"batteries|(?:single|per|each|1) battery|ah|discharged|flat battery|"
                       r"(?:first|initial|full) charge|standard charger|to 100|both at once")
        elif key in ("suction_pa", "airflow_cfm"):
            applies = r"mode|setting|at (?:the )?motor|at the end|motor (?:airflow|rating)|on carpet|test conditions"
        else:
            applies = (r"flat|standing|compressed|usable|pickup capacity|recovery capacity|"
                       r"less space|station clean|lower solution|not the size")
        # “Up to” is already in the runtime lead. Other fields would lose that bound.
        if key != "runtime_min":
            applies += r"|up to|maximum"
        return note if re.search(r"(?i)\b(?:" + applies + r")\b", words) else ""

    def spec_table(self, specs: dict) -> str:
        if not has_specs(specs):
            return ""
        def reading(key, claim):
            note = self.reading_condition(key, claim)
            if note:
                return self.claim(claim) + f'<div class="muted">{h(note)}</div>'
            return self.claim(claim)

        rows = []
        lb, kg = specs.get("weight_lb"), specs.get("weight_kg")
        paired = lb and kg and lb.get("src") and lb["src"] == kg.get("src")
        for k, v in specs.items():
            if not v or (paired and k == "weight_kg"):
                continue
            g = GLOSS_KEYS.get(k)
            lab = f'<a class="gl" href="../about.html#g-{g}" title="What this means">{h(spec_label(k))}</a>' if g else h(spec_label(k))
            value = reading(k, v)
            if paired and k == "weight_lb":
                value += reading("weight_kg", kg)
            rows.append(f"<tr><th>{lab}</th><td>{value}</td></tr>")
        return '<div class="table-wrap"><table data-specs="1"><thead><tr><th>Spec</th><th>Value (source · confidence)</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>"

    def is_store_number(self, claim):
        if not claim:
            return False
        return features.store_number(claim) or (
            claim.get("src"), claim.get("loc"), claim.get("v")
        ) in getattr(self, "store_listings", set())

    def order_number(self, claim, empty="—"):
        label = "Store number " if self.is_store_number(claim) else ""
        return label + self.claim(claim, empty=empty)

    def consumables_table(self, here, items, inherited=False) -> str:
        items = nonempty_list(items)
        if not items:
            return ""
        note = '<p class="inherit-note">Inherited from the family page.</p>' if inherited else ""
        heads = ["Kind", "Name", "Type code", "Part number", "Standard fit", "Listed replacement", "Interval", "Bag type", "Method / links"]
        if any(features.store_number(c.get("part_number")) for c in items):
            heads[3] = "Part or store number"
        grid = []
        for c in items:
            bag = self.a(here, "bag_type", c["bag_type"]) if c.get("bag_type") else ""
            chem = ""
            if c.get("chemical_for"):
                chem = "<ul>" + "".join(
                    f"<li>{h(x.get('target'))} {self.ref_list([x['ref']] if x.get('ref') else [])}</li>"
                    for x in c["chemical_for"]
                ) + "</ul>"
            meth = (h(words(c.get('method') or '')) + " " + h(c.get('heat') or '')).strip() + chem
            grid.append([h(words(c.get('kind'))), h(c.get('name')), self.claim(c.get('type_code'), empty=''),
                         self.order_number(c.get('part_number'), empty=''), self.claim(c.get('standard_fit'), empty=''),
                         self.claim(c.get('replacement_name'), empty=''),
                         self.claim(c.get('interval'), empty=''), bag, meth])
        empty_cell = lambda x: not x or x == '<span class="empty"></span>' or x == "None"
        keep = [i for i in range(len(heads)) if any(not empty_cell(r[i]) for r in grid)]
        cls = {3: ' class="pn"'}
        rows = ["<tr>" + "".join(f"<td{cls.get(i, '')}>{r[i]}</td>" for i in keep) + "</tr>" for r in grid]
        head = "".join(f'<th scope="col">{heads[i]}</th>' for i in keep)
        return note + f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>"

    def parts_table(self, items, inherited=False) -> str:
        items = nonempty_list(items)
        if not items:
            return ""
        note = '<p class="inherit-note">Inherited from the family page.</p>' if inherited else ""
        grid = []
        for p in items:
            variants = ""
            if p.get("variants"):
                variants = "<ul>" + "".join(f"<li>{self.claim(v)}</li>" for v in p["variants"]) + "</ul>"
            qty = h(p["qty"]) if p.get("qty") is not None else ""
            grid.append([h(p.get('name')), h(words(p.get('category'))), self.order_number(p.get('part_number'), empty='' if p.get('replacement_name') else '—'),
                         self.claim(p.get('replacement_name'), empty=''), qty, h(p.get('notes') or '') + variants])
        heads = ["Part", "Category", "Part number", "Listed replacement", "Qty", "Notes"]
        if any(features.store_number(p.get("part_number")) for p in items):
            heads[2] = "Part or store number"
        keep = [i for i in range(len(heads)) if i < 2 or any(r[i] not in ("", '<span class="empty"></span>') for r in grid)]
        rows = ["<tr>" + "".join(f"<td{' class=\"pn\"' if i == 2 else ''}>{r[i]}</td>" for i in keep) + "</tr>" for r in grid]
        head = "".join(f'<th scope="col">{heads[i]}</th>' for i in keep)
        return note + f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>"

    def variants_table(self, items):
        columns = []
        if any(v.get("label") and v["label"] != features.cval(v.get("color")) for v in items):
            columns.append(("label", "Label"))
        columns.extend((key, name) for key, name in (("number", "Number"), ("color", "Color"), ("ean", "EAN"))
                       if any(v.get(key) for v in items))
        head = "".join(f'<th scope="col">{label}</th>' for key, label in columns)
        rows = []
        for v in items:
            cells = [h(v.get(key)) if key == "label" else self.claim(v.get(key), empty="") for key, label in columns]
            rows.append("<tr><td>" + "</td><td>".join(cells) + "</td></tr>")
        return f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'

    def attachments_table(self, items, inherited=False) -> str:
        items = nonempty_list(items)
        if not items:
            return ""
        note = '<p class="inherit-note">Inherited from the family page.</p>' if inherited else ""
        columns = ["Attachment", "Standard", "Part number", "Source"]
        show = [0]
        if any(a.get("standard") is not None for a in items):
            show.append(1)
        if any(a.get("part_number") for a in items):
            show.append(2)
        if any(a.get("ref") for a in items):
            show.append(3)
        head = "".join(f'<th scope="col">{columns[i]}</th>' for i in show)
        rows = []
        for a in items:
            std = "yes" if a.get("standard") else ("no" if a.get("standard") is False else "")
            cells = [h(a.get("name")), std, self.claim(a.get("part_number"), empty=""),
                     self.ref_list([a["ref"]] if a.get("ref") else [])]
            rows.append("<tr>" + "".join(f"<td>{cells[i]}</td>" for i in show) + "</tr>")
        return note + f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'

    def fit_block(self, here, fit, inherited=False) -> str:
        if not fit:
            return ""
        note = '<p class="inherit-note">Inherited from the family page.</p>' if inherited else ""
        rows = []
        for key, label in (("hose_to_machine", "Hose to machine"), ("hose_to_wand", "Hose to wand"), ("wand_to_tool", "Wand to tool")):
            fid = fit.get(key)
            if fid:
                rows.append(f"<tr><th>{label}</th><td>{self.a(here, 'fitting', fid)}</td></tr>")
        if fit.get("power_nozzle_connection"):
            rows.append(f"<tr><th>Power nozzle</th><td>{self.claim(fit['power_nozzle_connection'])}</td></tr>")
        if fit.get("notes"):
            rows.append(f"<tr><th>Notes</th><td>{h(fit['notes'])}</td></tr>")
        body = '<div class="table-wrap"><table>' + "".join(rows) + "</table></div>" if rows else ""
        return note + body + self.ref_list(fit.get("refs"))

    def methods_table(self, methods, inherited=False) -> str:
        methods = nonempty_list(methods)
        if not methods:
            return ""
        note = '<p class="inherit-note">Inherited from the family page.</p>' if inherited else ""
        rows = []
        for m in methods:
            moist = m.get("moisture_level")
            moist_s = f' · {h(moist)} moisture <span class="muted">(editorial)</span>' if moist else ""
            via = m.get("via")
            via_s = f'<div class="muted">{"built in" if via == "native" else h(words(via))}{moist_s}</div>' if via or moist else ""
            if m.get("basis") == "editorial":
                basis = '<span class="badge editorial" title="The source does not use this method name; the wiki classified it from what the source describes.">our classification</span>'
            else:
                basis = '<span class="badge oem" title="The source itself uses this term.">source wording</span>'
            heated = m.get("heated", "n/a") if m.get("method") == "water_rinse_extraction" else "n/a"
            heated_s = {True: "yes", False: "no", None: '<span class="muted">not stated</span>'}.get(heated, "")
            rows.append(
                "<tr>"
                f"<td><strong>{h(METHOD_INFO.get(m.get('method'), words(m.get('method'))))}</strong>{via_s}</td>"
                f"<td>{basis}</td>"
                f"<td>{heated_s}</td>"
                f"<td>{self.claim(m.get('claim'))}</td>"
                "</tr>"
            )
        return note + '<div class="table-wrap"><table><thead><tr><th scope="col">Method</th><th scope="col">Basis</th><th scope="col">Heated water</th><th scope="col">What the source says</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>"

    def converts_table(self, here, items) -> str:
        items = nonempty_list(items)
        if not items:
            return ""
        rows = []
        for c in items:
            kit_part = self.a(here, "model", c["kit_part"]) if c.get("kit_part") else ""
            rows.append(
                "<tr>"
                f"<td>{h(c.get('kit'))}</td>"
                f"<td>{kit_part}</td>"
                f"<td>{h(words(c.get('method')))}</td>"
                f"<td>{self.ref_list([c['ref']] if c.get('ref') else [])}</td>"
                "</tr>"
            )
        return '<div class="table-wrap"><table><thead><tr><th>Kit</th><th>Kit page</th><th>Method</th><th>Source</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>"

    def issues_block(self, issues, inherited=False) -> str:
        issues = nonempty_list(issues)
        if not issues:
            return ""
        note = '<p class="inherit-note">Inherited from the family page.</p>' if inherited else ""
        parts = [note, '<p class="muted section-note">Each card summarises possible causes and fixes. Check the quoted source for your model.</p>']
        for iss in issues:
            causes = "".join(
                f"<li><strong>{h(c.get('cause'))}</strong> — {h(c.get('fix'))}</li>"
                for c in iss.get("causes") or []
            )
            extra = f'<p class="muted">{h(iss["notes"])}</p>' if iss.get("notes") else ""
            parts.append(
                f'<article class="card"><h3>{h(iss.get("symptom"))}</h3><ul>{causes}</ul>{extra}{self.ref_list(iss.get("refs"))}</article>'
            )
        return "".join(parts)

    def maint_block(self, items, inherited=False) -> str:
        items = nonempty_list(items)
        if not items:
            return ""
        note = '<p class="inherit-note">Inherited from the family page.</p>' if inherited else ""
        def pointer(p):  # tools/template_text.py: a manual-section pointer, not a summary of the steps
            st = p.get("steps") or []
            return len(st) == 1 and str(st[0]).startswith("The manual's “")
        allptr = all(pointer(p) for p in items)
        parts = [note, '<p class="muted section-note">' + ("Each card names the manual section that covers the task; the wiki does not reproduce those steps." if allptr else
                 "Each card summarises the task or points to the relevant manual section. Check the source for exact figures and warnings.") + "</p>"]
        for p in items:
            steps = "".join(f"<li>{h(s)}</li>" for s in p.get("steps") or [] if not str(s).startswith("Summary in our words"))
            if pointer(p):
                steps = None
            needed = ", ".join(h(x) for x in p.get("parts_needed") or [])
            interval = self.claim(p.get("interval"), empty="")
            parts.append(
                '<article class="card">'
                f'<h3>{h(p.get("task"))}</h3>'
                + (f'<div class="interval"><strong>When:</strong> {interval}</div>' if p.get("interval") else "")
                + (f'<p class="muted">Parts: {needed}</p>' if needed else "")
                + (f'<p>{h(p["steps"][0])}</p>' if steps is None else f'<ol class="steps">{steps}</ol>') + f'{self.ref_list(p.get("refs"))}</article>'
            )
        return "".join(parts)

    def sources_block(self, ids) -> str:
        ids = nonempty_list(ids)
        if not ids:
            return ""
        items = "".join(f"<li>{self.source_anchor(sid)}</li>" for sid in ids)
        return f"<ul>{items}</ul>"

    REL_LABEL = {"brand_of": "Brand / trademark", "licensed_by": "Licensee (made or sold under licence by)",
                 "made_by": "Made by", "design_lineage": "Uses technology"}

    def edge_basis(self, e) -> str:
        b = e.get("basis") or ""
        if b.startswith("feature /"):
            rule = b[len("feature "):]
            return h("Automatic keyword match in this machine's own manual (quoted below).")
        return h(b[:1].upper() + b[1:])

    def lineage_block(self, here, ident) -> str:
        """Outgoing edges (on a model/family page): what this machine is linked to.
        Incoming edges (on a tech/manufacturer page): which machines link here."""
        outgoing = self.wiki["edges_from"].get(ident) or []
        incoming = self.wiki["edges_to"].get(ident) or []
        if not outgoing and not incoming:
            return ""
        def weak(e):  # a technology link resting only on one or two words ("Canister") says nothing; not shown
            return e.get("rel") == "design_lineage" and all(len(str(r.get("quote") or "").split()) < 3 for r in e.get("evidence") or [{}])
        outgoing = [e for e in outgoing if not weak(e)]
        incoming = [e for e in incoming if not weak(e)]
        if not outgoing and not incoming:
            return ""
        def conf(e):
            c = e.get("conf") or ""
            return "" if c == "high" else f'<span class="conf conf-{h(c)}">{h(c)}</span>'
        out = []
        tech = [e for e in outgoing if e.get("rel") == "design_lineage"]
        outgoing = [e for e in outgoing if e.get("rel") != "design_lineage"]
        if tech:
            items = "".join(f'<li>{self.a(here, "tech_milestone", e.get("to"))}: ' + "; ".join(f'{self.source_anchor(r.get("src"), r.get("loc"))} “{h(r.get("quote"))}”' for r in e.get("evidence") or []) + "</li>" for e in tech)
            tech_html = ('<details class="machine-links"><summary>Technologies this machine\'s manual mentions (' + str(len(tech)) + ')</summary>'
                         '<p class="muted">Found automatically: each link is a keyword in the quoted line of this machine\'s own manual, not an editorial classification.</p>'
                         f'<ul class="plain">{items}</ul></details>')
        else:
            tech_html = ""
        if outgoing:
            rows = []
            order = {"brand_of": 0, "licensed_by": 1, "made_by": 2, "design_lineage": 3}
            for e in sorted(outgoing, key=lambda e: order.get(e.get("rel"), 9)):
                if e.get("rel") in ("made_by", "brand_of", "licensed_by"):
                    dst = self.a(here, "manufacturer", e.get("to"))
                else:
                    dst = self.a(here, "tech_milestone", e.get("to"))
                rows.append(f"<tr><td>{h(self.REL_LABEL.get(e.get('rel'), words(e.get('rel'))))}</td><td>{dst}</td><td>{conf(e)}</td>"
                            f"<td>{self.edge_basis(e)}{self.ref_list(e.get('evidence'))}</td></tr>")
            out.append('<div class="table-wrap"><table><thead><tr><th scope="col">Link</th><th scope="col">To</th><th scope="col">Confidence</th><th scope="col">Evidence</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")
        if tech_html:
            out.append(tech_html)
        if incoming and len(incoming) > 12:
            by_brand = collections.defaultdict(list)
            for e in incoming:
                d = self.wiki["models"].get(e["from"]) or self.wiki["families"].get(e["from"]) or {}
                by_brand[d.get("brand") or "?"].append(e)
            out.append(f'<p class="muted">{len(incoming)} machine pages link here. Each link\'s evidence quote is on the machine page.</p>')
            for br in sorted(by_brand, key=lambda x: brand_name(x).lower()):
                items = []
                for e in sorted(by_brand[br], key=lambda e: e["from"]):
                    kind = "model" if e["from"] in self.wiki["models"] else "family"
                    lab = "" if len({x.get("rel") for x in incoming}) == 1 else f' <span class="muted">{h(self.REL_LABEL.get(e.get("rel"), words(e.get("rel"))).lower())}</span>'
                    items.append(f'<li>{self.a(here, kind, e["from"])}{lab}</li>')
                out.append(f'<h3>{h(brand_name(br))} ({len(items)})</h3><ul class="cols">' + "".join(items) + "</ul>")
            return "".join(out)
        if incoming:
            rows = []
            for e in sorted(incoming, key=lambda e: e.get("from") or ""):
                src = self.a(here, "model", e["from"]) if e["from"] in self.wiki["models"] else self.a(here, "family", e["from"])
                rows.append(f"<tr><td>{src}</td><td>{h(self.REL_LABEL.get(e.get('rel'), words(e.get('rel'))))}</td><td>{conf(e)}</td>"
                            f"<td>{self.edge_basis(e)}{self.ref_list(e.get('evidence'))}</td></tr>")
            out.append(f'<p class="muted">{len(incoming)} machine pages link here.</p><div class="table-wrap"><table><thead><tr><th scope="col">Machine</th><th scope="col">Link</th><th scope="col">Confidence</th><th scope="col">Evidence</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")
        return "".join(out)

    def disputes_block(self, disputes) -> str:
        disputes = nonempty_list(disputes)
        if not disputes:
            return ""
        parts = []
        for d in disputes:
            claims = "".join(f"<li>{self.claim(c)}</li>" for c in d.get("claims") or [])
            note = f'<p class="muted">{h(d.get("note"))}</p>' if d.get("note") else ""
            parts.append(f'<div class="callout"><strong>Dispute — {h(d.get("point"))}</strong>{note}<ul>{claims}</ul><p class="muted">Sources disagree; none is chosen.</p></div>')
        return "".join(parts)

    def mfr_for_brand(self, brand: str):
        if brand in self.wiki["manufacturers"]:
            return self.wiki["manufacturers"][brand]
        for m in self.wiki["manufacturers"].values():
            if brand in (m.get("brands_in_wiki") or []):
                return m
        return None

    def resolve_refs(self, here: str, body: str) -> str:
        """Turn claim citation placeholders into superscript [n] footnotes and append a References list
        (before the Sources heading if the page has one). One number per source; each distinct passage
        (page and quote) cited from it is listed under it with a back-link letter, as on Wikipedia."""
        order, passages = {}, {}
        def one(mt):
            sid, loc, k = mt.group(1), mt.group(2), mt.group(3)
            n = order.setdefault(sid, len(order) + 1)
            note = self._ref_notes[int(k)] if k else ""
            plist = passages.setdefault(sid, [])
            key = (loc, note)
            if key not in plist:
                plist.append(key)
            j = plist.index(key)
            tip = h(self.source_label(sid)) + (f", {h(loc)}" if loc else "")
            target = f"cite-{n}-{j + 1}" if (loc or note) else f"cite-{n}"
            return f'<sup class="reference"><a href="#{target}" title="{tip}">[{n}]</a></sup>'
        body = _REF_RE.sub(one, body)
        if not order:
            return body
        items = []
        for sid, n in order.items():
            pl = [(j, loc, note) for j, (loc, note) in enumerate(passages.get(sid, [])) if loc or note]
            sub = ""
            if pl:
                sub = '<ul class="ref-passages">' + "".join(
                    f'<li id="cite-{n}-{j + 1}"><span class="ref-letter">{chr(97 + j) if j < 26 else j + 1}</span> '
                    + (f'<span class="ref-loc">{h(loc)}</span>' if loc else "") + note + "</li>" for j, loc, note in pl) + "</ul>"
            items.append(f'<li id="cite-{n}">{self.source_anchor(sid)}{sub}</li>')
        block = f'<h2 id="references">References</h2><ol class="references">{"".join(items)}</ol>'
        m = re.search(r'<h2(?: id="sources")?>Sources</h2>', body)
        return (body[:m.start()] + block + body[m.start():]) if m else body + block

    def auto_toc(self, here: str, body: str) -> str:
        """Numbered 'Contents' box (MediaWiki style) before the first h2 on pages with 4+ sections.
        Headings without an id get one; existing ids are kept so URLs and anchors stay the same."""
        if here in ("index.html", "search.html", "404.html", "random.html"):
            return body
        heads = list(re.finditer(r"<h([23])(\b[^>]*)>(.*?)</h\1>", body, re.S))
        n2 = sum(1 for x in heads if x.group(1) == "2")
        if n2 < 4:
            return body
        use3 = len(heads) <= 20
        used = set(re.findall(r"""\bid=["']([^"']+)["']""", body))
        out, pos, entries = [], 0, []
        for mt in heads:
            lvl, attrs, inner = mt.group(1), mt.group(2), mt.group(3)
            if lvl == "3" and not use3:
                continue
            idm = re.search(r"""\bid=["']([^"']+)["']""", attrs)
            if idm:
                hid = idm.group(1)
            else:
                base = _slug_id(inner); hid = base; k = 2
                while hid in used:
                    hid = f"{base}-{k}"; k += 1
                used.add(hid)
                out.append(body[pos:mt.start()]); out.append(f"<h{lvl}{attrs} id=\"{hid}\">{inner}</h{lvl}>"); pos = mt.end()
            entries.append((lvl, hid, strip_tags(inner).strip()))
        out.append(body[pos:])
        body = "".join(out)
        lis, c2, c3, open3 = [], 0, 0, False
        for lvl, hid, text in entries:
            if lvl == "2":
                if open3: lis.append("</ol></li>"); open3 = False
                elif lis: lis.append("</li>")
                c2 += 1; c3 = 0
                lis.append(f'<li><a href="#{h(hid)}"><span class="tocnumber">{c2}</span> <span class="toctext">{h(text)}</span></a>')
            else:
                if c2 == 0:
                    continue
                if not open3: lis.append("<ol>"); open3 = True
                c3 += 1
                lis.append(f'<li><a href="#{h(hid)}"><span class="tocnumber">{c2}.{c3}</span> <span class="toctext">{h(text)}</span></a></li>')
        lis.append("</ol></li>" if open3 else "</li>")
        toc = f'<nav class="toc-box" aria-label="Contents"><h2 class="toc-title">Contents</h2><ol>{"".join(lis)}</ol></nav>'
        body = re.sub(r'<nav class="toc" aria-label="[^"]*">.*?</nav>', "", body, flags=re.S)
        first = re.search(r"<h2\b", body)
        return body[:first.start()] + toc + body[first.start():] if first else body

    def shell(self, here: str, title: str, body: str, crumbs=None, desc=None) -> str:
        # private build: everything is noindex. Tier C (known/) pages stay noindex in any build.
        css = rel(here, "style.css")
        home = rel(here, "index.html")
        search = rel(here, "search.html")
        cats = getattr(self, "_cats", None) or []; self._cats = []
        body = self.resolve_refs(here, body)
        body = mark_lead(body)
        body = self.auto_toc(here, body)
        hm = re.search(r"<h1\b[^>]*>(.*?)</h1>", body, re.S)
        heading = hm.group(1) if hm else h(title)
        if hm:
            body = body[:hm.start()] + body[hm.end():]
        side = []
        for sec, links in SIDEBAR:
            lis = "".join(f'<li><a href="{h(rel(here, t))}"' + (' aria-current="page"' if t == here else "") + (' rel="nofollow"' if t.startswith("known/") else "") + f">{h(l)}</a></li>" for t, l in links)
            sid = "p-" + _slug_id(sec)
            side.append(f'<div class="portal" role="group" aria-labelledby="{sid}"><h2 id="{sid}">{h(sec)}</h2><ul>{lis}</ul></div>')
        tabs = [f'<a href="{h(rel(here, here))}" aria-current="page">{"Main page" if here == "index.html" else "Article"}</a>']
        if re.search(r'id="sources"', body):
            tabs.append('<a href="#sources">Sources</a>')
        if re.search(r'id="references"', body):
            tabs.append('<a href="#references">References</a>')
        crumb_html = ""
        if crumbs and here != "index.html":
            bits = []
            for href, label in crumbs[:-1] if len(crumbs) > 1 else crumbs:
                bits.append(f'<a href="{h(rel(here, href))}">{h(label)}</a>' if href else h(label))
            crumb_html = '<nav class="crumbs" aria-label="Breadcrumb">' + ' <span class="sep" aria-hidden="true">›</span> '.join(bits) + "</nav>"
        cat_html = ""
        if cats:
            cat_html = ('<div class="catlinks"><a href="' + h(rel(here, "categories/index.html")) + '">Categories</a>: <ul>'
                        + "".join(f"<li>{c}</li>" for c in cats) + "</ul></div>")
        foot_links = " · ".join(f'<a href="{h(rel(here, t))}">{h(l)}</a>' for t, l in (
            ("about.html", "About Vacuum Wiki"), ("legal.html", "Legal notes"), ("takedown.html", "Rights requests"),
            ("bot.html", "Crawler"), ("methodology.html", "Method and tiers"), ("changelog.html", "Recent changes"),
            ("missing-model.html", "Missing a model?")))
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<script>document.documentElement.className += " js";</script>
<meta name="robots" content="noindex,nofollow">
<title>{h(title)} · Vacuum wiki (preview)</title>
<meta name="description" content="{h(desc or '')}">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' fill='%23fff'/%3E%3Ctext x='16' y='24' font-family='Georgia,serif' font-size='24' text-anchor='middle' fill='%23202122'%3EV%3C/text%3E%3C/svg%3E">
<link rel="stylesheet" href="{h(css)}">
</head>
<body>
<a class="skip" href="#content">Skip to content</a>
<div class="banner">Preview build <span>— not indexed by search engines; no advertising, analytics or affiliate links.</span></div>
<header class="site">
<div class="header-inner">
<button class="menu-toggle" type="button" aria-controls="site-nav" aria-expanded="false">Menu</button>
<a class="brand-lockup" href="{h(home)}">Vacuum Wiki</a>
<form class="search-mini" action="{h(search)}" method="get" role="search">
<input type="search" name="q" placeholder="Search Vacuum Wiki" aria-label="Search Vacuum Wiki">
<button type="submit">Search</button>
</form>
</div>
</header>
<div class="page">
<main id="content">
<nav class="tabs" aria-label="Sections">{"".join(tabs)}</nav>
<div class="mw-body">
<h1 class="firstHeading">{heading}</h1>
<div class="body-content">
{'' if here == "index.html" else '<p class="tagline">From Vacuum Wiki</p>'}
{crumb_html}
{body}
{cat_html}
</div>
</div>
</main>
<nav class="sidebar" id="site-nav" aria-label="Wiki">
{"".join(side)}
</nav>
</div>
<script>(function(){{var b=document.querySelector(".menu-toggle");if(!b)return;b.addEventListener("click",function(){{var o=document.body.classList.toggle("nav-open");b.setAttribute("aria-expanded",o?"true":"false");}});}})();</script>
<footer class="site"><div class="inner">
<p>Preview build compiled from <code>data/</code>. Every numeric/spec value on model pages is a sourced claim or is absent.
No analytics, no ads, no affiliate links.</p>
<p class="foot-legal">Facts (specs, model and part numbers, dates) are free to cite; please link the page. The wiki's own text, tables and data are licensed CC BY 4.0. Quotes belong to the makers they come from. Photos carry their own credit and licence.
This wiki is independent and not affiliated with, sponsored or endorsed by any manufacturer; brand and model names belong to their owners and are used only to identify products.</p>
<p class="foot-links">{foot_links}</p>
</div></footer>
</body></html>
"""

    LICENSE_LABEL = {"CC0-1.0": "CC0 1.0 (public domain dedication)", "PD": "Public domain", "PD-self": "Public domain (released by the author)",
                     "PD-US-gov": "Public domain (US government work)", "owner": "© owner, used with permission", "press-kit": "Press-kit licence", "permission": "Used with permission"}

    def _private_caption(self, im, kind_lab, itype, lic, mod):
        if im.get("kind") == "patent":
            # The description includes the inventor and sheet. Preserve any assignment
            # details in the credit, without presenting the recorded licence as verified.
            subject = im.get("depicts") or ""
            credit = im.get("author") or ""
            if credit and credit not in subject:
                name = credit.partition(" (")[0]
                if name and f"({name}, " in subject:
                    subject = subject.replace(f"({name}, ", f"({credit}, ", 1)
                else:
                    subject = f"{subject} — {credit}" if subject else credit
            cap = (f'{kind_lab}{h(subject)}. <a href="{h(im["source_url"])}" rel="noopener noreferrer">USPTO copy</a>.'
                   f'{mod} Commercial reuse has not been verified.')
        else:
            lab = self.LICENSE_LABEL.get(lic) or lic.replace("CC-BY-SA-", "CC BY-SA ").replace("CC-BY-", "CC BY ")
            # rel="license" describes the main content of the document. These terms concern one image.
            lic_html = f'<a href="{h(im["license_url"])}" rel="noopener noreferrer">{h(lab)}</a>' if im.get("license_url") else h(lab)
            title = h((im.get("title") or "").removeprefix("File:") or "Image source")
            source = f'<a href="{h(im["source_url"])}" rel="noopener noreferrer">{title}</a>'
            author = im.get("author") or "unknown"
            subject = f'{kind_lab}{h(im.get("depicts") or "")}.'
            if im.get("kind") == "commons":
                credit = " (author unknown)" if author.casefold() in ("unknown", "unknown author") else f" by {h(author)}"
                cap = (f'{subject} {source}{credit}, via Wikimedia Commons. Our image record lists “{lic_html}”.{mod}'
                       ' Commercial reuse has not been verified.')
            else:
                cap = (f'{subject} {"Photo" if itype == "photo" else "Picture"}: {source}'
                       f' by {h(author)}, {lic_html}, via {h(im.get("publisher") or "source")}.{mod}')
        return cap

    def _figure(self, here, im, cls):
        lic = im.get("license") or ""
        alt = h(im.get("alt") or im.get("depicts") or "")
        dims = im if im.get("width") and im.get("height") else (asset_manifest().get(im.get("file") or "") or {})  # no file reads: bytes may be in R2
        wh = f' width="{int(dims["width"])}" height="{int(dims["height"])}"' if dims.get("width") and dims.get("height") else ""
        mod = f' {h(im["modified"])}.' if im.get("modified") else ""
        img = f'<a href="{h(rel(here, im["file"]))}"><img src="{h(rel(here, im["file"]))}" alt="{alt}"{wh} loading="{'eager' if cls == 'lead' else 'lazy'}" decoding="async"></a>'
        itype = imagetypes.image_type(im)
        kind_lab = f'<span class="badge itype" title="{h(imagetypes.TYPES.get(itype, ""))}">{h(imagetypes.LABEL[itype])}</span> ' if itype in imagetypes.LABEL else ""
        if lic == "unlicensed-demo":
            cap = (f'{kind_lab}{h(im.get("depicts") or "")}. <span class="badge demo-img" title="Copied from the maker\'s or a retailer\'s page as a stand-in on this private test site. '
                   f'Not licensed; replaced or removed before launch.">Demo placeholder, not licensed</span> '
                   f'Picture: <a href="{h(im["source_url"])}" rel="noopener noreferrer nofollow">{h(im.get("publisher") or "source page")}</a>, retrieved {h(im.get("retrieved") or "")}.')
        elif not features.PUBLIC:
            cap = self._private_caption(im, kind_lab, itype, lic, mod)
        elif im.get("kind") == "patent":
            cap = (f'{kind_lab}{h(im.get("depicts") or "")}. <a href="{h(im["source_url"])}" rel="noopener noreferrer">USPTO copy</a>; '
                   f'<span title="{h(im.get("license_note") or "")}">{h(self.LICENSE_LABEL.get(lic) or lic)} (US patent drawing)</span>.')
        else:
            lab = self.LICENSE_LABEL.get(lic) or lic.replace("CC-BY-SA-", "CC BY-SA ").replace("CC-BY-", "CC BY ")
            lic_html = f'<a href="{h(im["license_url"])}" rel="license noopener noreferrer">{h(lab)}</a>' if im.get("license_url") else h(lab)
            src = "Wikimedia Commons" if im.get("kind") == "commons" else (im.get("publisher") or "source")
            cap = (f'{kind_lab}{h(im.get("depicts") or "")}. {"Photo" if itype == "photo" else "Picture"}: <a href="{h(im["source_url"])}" rel="noopener noreferrer">{h((im.get("title") or "").removeprefix("File:"))}</a>'
                   f' by {h(im.get("author") or "unknown")}, {lic_html}, via {h(src)}.{mod}')
        return f'<figure class="photo {cls}">{img}<figcaption>{cap}</figcaption></figure>'

    def ordered_images(self, target_kind, target):
        """licensed pictures first (lead role first), demo placeholders after; demo pictures are dropped outside launch_mode demo"""
        imgs = [im for im in (self.wiki["images"].get((target_kind, target)) or []) if im.get("license") != "unlicensed-demo" or LAUNCH_MODE == "demo"]
        # real photos first (tools/imagetypes.py): a manual page, spec sheet, diagram or drawing is never picked ahead of a photo
        return sorted(imgs, key=lambda im: (not imagetypes.is_photo(im), im.get("license") == "unlicensed-demo", im.get("role") != "lead"))

    def images_block(self, here, target_kind, target) -> str:
        """Infobox lead picture (floats right on wide screens); the rest go to a 'More pictures' gallery that write()
        places before the Sources heading. Files are local copies with a credit line; never hotlinked."""
        imgs = self.ordered_images(target_kind, target)
        self._gallery = ""
        if not imgs:
            return ""
        li = imagetypes.pick_lead(imgs, target_kind)  # None: no genuine photo, so no lead picture rather than a wrong one
        lead = imgs[li] if li is not None else None
        rest = [im for i, im in enumerate(imgs) if i != li][:8]
        if rest:
            self._gallery = (f'<h2 id="gallery">More pictures ({len(rest)})</h2><div class="gallery">' + "".join(self._figure(here, im, "thumb") for im in rest) + "</div>")
        if lead is None:
            return ""
        return f'<aside class="infobox-pic">{self._figure(here, lead, "lead")}</aside>'

    VIDEO_KINDS = [("operation-guide", "How-to and operation guides"), ("review", "Reviews"), ("repair", "Repair and maintenance"),
                   ("teardown", "Teardowns"), ("history", "History")]
    VIDEO_DISCLAIMER = ("External links, unaffiliated. These videos are on YouTube or Vimeo and are not hosted or endorsed by this wiki (we only checked that each exists and names the machine or topic in its title); "
                        "the notes are our own summaries. Thumbnails load from the video platform.")

    def video_item(self, here, v, show_target=None) -> str:
        url = v.get("url") or ""
        thumb = (f'<a class="vthumb" href="{h(url)}" rel="noopener noreferrer external" tabindex="-1" aria-hidden="true">'
                 f'<img src="{h(v["thumbnail_url"])}" alt="{h("Thumbnail: " + v["title"])}" width="160" height="90" loading="lazy" decoding="async" referrerpolicy="no-referrer"></a>') if v.get("thumbnail_url") else ""
        off = ' <span class="badge vofficial" title="Posted by the manufacturer\'s own channel">official</span>' if v.get("official") else ""
        meta = [h(v.get("channel") or "")]
        if v.get("published"): meta.append(h(v["published"]))
        if v.get("language") and v["language"] != "en": meta.append(h(v["language"]))
        tgt = f'<div class="vtarget">{show_target}</div>' if show_target else ""
        return (f'<li class="video">{thumb}<div class="vbody"><a class="vtitle" href="{h(url)}" rel="noopener noreferrer external">{h(v.get("title"))}</a>'
                f' <span class="vplat">{"Vimeo" if v.get("platform") == "vimeo" else "YouTube"} ↗</span>{off}<div class="vmeta">{" · ".join(meta)}</div><p class="vnote">{h(v.get("note"))}</p>{tgt}</div></li>')

    def videos_block(self, here, target_kind, target, also=None) -> str:
        """External video links grouped by kind. `also` = [(label_html, videos)] shown under a sub-heading (e.g. family videos on a model page)."""
        own = list(self.wiki["videos"].get((target_kind, target)) or [])
        extra = [(lab, vs) for lab, vs in (also or []) if vs]
        if not own and not extra:
            return ""
        out = ['<section class="videos" id="videos"><h2>Videos</h2>', f'<p class="muted vdisc">{h(self.VIDEO_DISCLAIMER)}</p>']
        by = collections.defaultdict(list)
        for v in own:
            by[v.get("kind")].append(v)
        for k, lab in self.VIDEO_KINDS:
            if by.get(k):
                out.append(f'<h3>{h(lab)}</h3><ul class="vlist">' + "".join(self.video_item(here, v) for v in by[k]) + "</ul>")
        for lab, vs in extra:
            out.append(f'<h3>{lab}</h3><ul class="vlist">' + "".join(self.video_item(here, v) for v in vs) + "</ul>")
        out.append(f'<p class="muted"><a href="{h(rel(here, "videos.html"))}">All videos by type and brand</a></p></section>')
        return "".join(out)

    def videos_page(self):
        here = "videos.html"
        rows = []  # (kind, brand, target_kind, target, v)
        for (tk, tg), vs in self.wiki["videos"].items():
            if tk == "brand": br = tg
            elif tk == "model": br = (self.wiki["models"].get(tg) or {}).get("brand")
            elif tk == "family": br = (self.wiki["families"].get(tg) or {}).get("brand")
            else: br = None
            for v in vs:
                rows.append((v.get("kind"), br, tk, tg, v))
        if not rows:
            return
        kc = collections.Counter(r[0] for r in rows)
        b = ["<h1>Videos</h1>", f'<p class="lede">{len(rows)} external videos linked from {len(self.wiki["videos"])} pages: operation guides (mostly from the makers\' own channels), independent reviews, repairs and teardowns. Each one was checked to exist and to name the machine in its title.</p>',
             f'<div class="callout"><strong>External links, unaffiliated.</strong> {h(self.VIDEO_DISCLAIMER.split(". ", 1)[1])}</div>',
             '<nav class="toc" aria-label="Video types">' + " ".join(f'<a href="#k-{k}">{h(lab)} ({kc[k]})</a>' for k, lab in self.VIDEO_KINDS if kc.get(k)) + "</nav>"]
        def tlink(tk, tg):
            if tk == "tech_milestone": return self.a(here, "tech_milestone", tg)
            return self.a(here, tk, tg)
        for k, lab in self.VIDEO_KINDS:
            ks = [r for r in rows if r[0] == k]
            if not ks: continue
            b.append(f'<h2 id="k-{k}">{h(lab)} ({len(ks)})</h2>')
            byb = collections.defaultdict(list)
            for r in ks: byb[r[1] or ""].append(r)
            for br in sorted(byb, key=lambda x: (x == "", brand_name(x) if x else "")):
                b.append(f'<h3>{self.a(here, "brand", br) if br else "General and technology"}</h3><ul class="vlist">')
                for _, _, tk, tg, v in sorted(byb[br], key=lambda r: (r[2] != "brand", r[3], r[4].get("title") or "")):
                    b.append(self.video_item(here, v, show_target="On: " + tlink(tk, tg)))
                b.append("</ul>")
        self.write(here, "Videos", "".join(b), [("index.html", "Home"), (None, "Videos")],
                   desc="External video links: operation guides from the makers' channels, independent reviews, repairs and teardowns, grouped by type and brand.")

    def write(self, here: str, title: str, body: str, crumbs=None, desc=None, draft=False):
        if not desc:  # first lede / paragraph, else a generic line
            import re as _re
            m = _re.search(r'<p class="(?:lede|summary)">(.*?)</p>', body, _re.S) or _re.search(r"<p>(.*?)</p>", body, _re.S)
            desc = strip_tags(_REF_RE.sub("", m.group(1))) if m else f"{title}: sourced vacuum wiki page."
        if len(desc) > 200:
            desc = desc[:197].rsplit(" ", 1)[0] + "…"
        gal = getattr(self, "_gallery", ""); self._gallery = ""
        if gal:
            import re as _re2
            m2 = _re2.search(r'<h2(?: id="sources")?>Sources</h2>', body)
            body = (body[:m2.start()] + gal + body[m2.start():]) if m2 else body + gal
        path = self.out / here
        path.parent.mkdir(parents=True, exist_ok=True)
        html_s = self.shell(here, title, body=stack_tables(body), crumbs=crumbs, desc=desc)
        if draft:  # linked from the sidebar or footer, but never in all.html, search or the sitemap
            html_s = html_s.replace('<meta name="robots" content="noindex,nofollow">', '<meta name="robots" content="noindex,nofollow">\n<meta name="wiki-draft" content="1">', 1)
        html_s = features.finalize_html(self, here, html_s, crumbs=crumbs, draft=draft)
        if unsafe := unsafe_links(html_s):
            sys.exit(f"refused: {here} has a link that is not a web address ({', '.join(unsafe)}:)")
        path.write_text(html_s, encoding="utf-8")
        self.pages_written += 1
        if not draft:
            self.written.append((here, title))

    def badges(self, *items):
        out = []
        for it in items:
            if not it:
                continue
            if isinstance(it, tuple):
                cls, label = it
            else:
                cls, label = it, it
            tip = STATUS_INFO.get(cls)
            t_attr = f' title="{h(tip)}"' if tip else ""
            out.append(f'<span class="badge {h(cls)}"{t_attr}>{h(label)}</span>')
        return '<div class="badges">' + "".join(out) + "</div>" if out else ""

    @staticmethod
    def distinct_parts(parts, supplies):
        # Shared manuals can list the same exhaust filter under parts and supplies.
        # Only suppress a plain duplicate with the very same number and source.
        known = {(c["part_number"].get("src"), c["part_number"].get("v"))
                 for c in supplies or [] if c.get("kind") == "filter" and c.get("part_number")}
        def duplicate(p):
            number = p.get("part_number") or {}
            return (p.get("category") == "filter" and number.get("src") and number.get("v")
                    and (number["src"], number["v"]) in known
                    and not any(p.get(k) for k in ("notes", "variants", "qty", "replacement_name")))
        return [p for p in parts or [] if not duplicate(p)]

    def model_page(self, m):
        here = page_path("model", m["id"])
        fam = self.wiki["families"].get(m.get("family")) or {}
        inherit = bool(m.get("inherit_from_family") and fam)
        specs = merge_specs(m.get("specs"), fam.get("specs"), inherit)
        cons, cons_i = merge_list(m.get("consumables"), fam.get("consumables"), inherit)
        parts, parts_i = merge_list(m.get("parts"), fam.get("parts"), inherit)
        parts = self.distinct_parts(parts, cons)
        parts_i = bool(parts and parts_i)
        atts, atts_i = merge_list(m.get("attachments"), fam.get("attachments"), inherit)
        issues, issues_i = merge_list(m.get("issues"), fam.get("issues"), inherit)
        maint, maint_i = merge_list(m.get("maintenance"), fam.get("maintenance"), inherit)
        methods, methods_i = merge_list(m.get("cleaning_methods"), fam.get("cleaning_methods"), inherit)
        converts = nonempty_list(m.get("converts_with")) or (nonempty_list(fam.get("converts_with")) if inherit else [])
        fit = m.get("fit") or ((fam.get("fit") if inherit else None))
        fit_i = inherit and not m.get("fit") and fam.get("fit")
        years = m.get("years") or (fam.get("years") if inherit else None)

        b = []
        b.append(f'<h1>{h(m.get("name"))}</h1>')
        if any(self.wiki["sources"].get(claim["src"], {}).get("copy_missing")
               for _, claim, _ in walk_nodes(m)):
            b.append('<p class="callout quiet">We can’t recheck some claims on this page. '
                     'The source list shows which saved copies are missing.</p>')
        if m.get("_listed_as"):
            b.append(f'<p class="muted listed-as">Listed in the source as: {h(m["_listed_as"])}</p>')
        pic = self.images_block(here, "model", m["id"]).replace('<aside class="infobox-pic">', "").replace("</aside>", "")
        tier = self.tier(m)
        rows = [("Brand", self.a(here, "brand", m.get("brand")))]
        if fam:
            rows.append(("Family", self.a(here, "family", fam["id"])))
        rows.append(("Model number", self.claim(m.get("model_number"))))
        if m.get("aliases"):
            rows.append(("Also numbered", ", ".join(self.claim(a) for a in m["aliases"] if is_claim(a))))
        # A steam cleaner shares the category with mops, but may have a canister body.
        steam_cleaner = m.get("type") == "steam_mop" and m.get("subtype") == "steam_cleaner"
        machine_type = "steam cleaner" if steam_cleaner else type_singular(m.get("type"))
        _tl = self.a(here, "category", m.get("type"), machine_type[:1].upper() + machine_type[1:])
        if self.tier(m) == "A" and not m.get("type_basis"):  # honest: the type is an editor's call, no quote states it yet
            _tl += ' <span class="muted type-unquoted" title="No cited document has been quoted for the machine type yet; it was assigned by an editor.">(type not yet quoted)</span>'
        rows.append(("Type", _tl))
        if m.get("subtype") and m.get("subtype") != m.get("type") and not steam_cleaner:
            rows.append(("Subtype", h(subtype_singular(m.get("subtype")))))
        if m.get("type_basis"):
            rows.append(("Maker's category" if self.tier(m) == "B" else "Type as stated", self.claim(m.get("type_basis"))))
        if years:
            rows.append(("Years", self.claim(years)))
        if m.get("region"):
            rows.append(("Region", h(m["region"])))
        stt = m.get("status")
        # page status and verification are about the page, not the machine: a one-line notice above the lead, not infobox rows
        if tier == "A":
            _acc = f' ({h(m.get("accuracy"))})' if m.get("accuracy") and m.get("accuracy") != "sourced" else ""
            _st = f' Page status: <span title="{h(STATUS_INFO.get(stt, ""))}">{h(str(stt))}</span>.' if stt else ""
            b.append(f'<p class="page-notice">Values on this page are <a href="{h(rel(here, "about.html#tiers"))}">quote-checked</a>{_acc} against the cited documents.{_st}</p>')
        b.append(f'<table class="infobox"><caption>{h(m.get("name"))}</caption><tbody>'
                 + (f'<tr><td colspan="2" class="infobox-image">{pic}</td></tr>' if pic else "")
                 + "".join(f'<tr><th scope="row">{k}</th><td>{v}</td></tr>' for k, v in rows) + "</tbody></table>")
        if tier == "B":
            au = m.get("auto") or {}
            from urllib.parse import urlsplit as _us
            host = _us(au.get("page_url") or "").netloc
            b.append(f'<div class="callout tier-b-note"><strong>Auto-extracted, not checked against a manual.</strong> Taken from the <a href="{h(au.get("page_url"))}" rel="noopener noreferrer">{h(host)} product page</a>, '
                     f'retrieved {h(au.get("retrieved"))}. '
                     f'<a href="{h(rel(here, "about.html#tiers"))}">About tiers</a>.</div>')
        b.append(self.model_summary(m, fam, specs, cons, parts, issues, maint))
        b.append(self.recall_callouts(here, m["id"]))
        for _iss in issues or []:
            _sym = str(_iss.get("symptom") or "")
            if _sym.upper().startswith("SAFETY RECALL"):
                b.append(f'<div class="callout recall" role="alert"><strong>{h(_sym)}</strong> — check the model number before use. Details and the official notice are under <a href="#issues">Troubleshooting</a>.</div>')
        self._cats_pending = [self.a(here, "brand", m.get("brand"), brand_name(m.get("brand")) + " models"),
                              self.a(here, "category", m.get("type"), type_label(m.get("type")))]
        if fam:
            self._cats_pending.append(self.a(here, "family", fam["id"], (fam.get("name") or fam["id"]) + " family"))
        self._cats_pending.append(f'<a href="{h(rel(here, "about.html#tiers"))}">' + ("Quote-checked model pages" if tier == "A" else "Auto-extracted model pages") + "</a>")
        if inherit:
            _inh = [n for n, flag in (("bags and filters", cons_i), ("parts", parts_i), ("attachments", atts_i), ("fittings", fit_i), ("troubleshooting", issues_i), ("maintenance", maint_i), ("cleaning methods", methods_i)) if flag]
            _fl = self.a(here, "family", fam["id"])
            if _inh:
                _lst = ", ".join(_inh[:-1]) + (" and " if len(_inh) > 1 else "") + _inh[-1]
                b.append(f'<p class="inherit-note">The {_fl} family page supplies the {h(_lst)} below.</p>')
            else:
                b.append(f'<p class="inherit-note">See the {_fl} family page for shared information.</p>')
        if m.get("use_surface"):
            b.append("<p>Use surfaces: " + ", ".join(h(x) for x in m["use_surface"]) + "</p>")

        if m.get("variants"):
            b.append("<h2>Variants</h2>")
            b.append(self.variants_table(m["variants"]))
        if has_specs(specs) or m.get("listed_attributes"):
            b.append('<h2 id="specs">Specs</h2>')
        if has_specs(specs):
            b.append(f'<p class="section-note">What the terms mean: <a href="{h(rel(here, "about.html#glossary"))}">glossary</a>. Compare with another machine: <a href="{h(rel(here, "compare.html?a=" + m["id"]))}">compare</a>.</p>')
            b.append(self.spec_table(specs))
        if m.get("listed_attributes"):
            b.append('<h3>Other attributes the product page lists</h3><p class="muted">Manufacturer listings. These have not been checked against a manual.</p>')
            b.append('<div class="table-wrap"><table><thead><tr><th>Label</th><th>Value</th></tr></thead><tbody>' + "".join(
                f'<tr><th>{h(a.get("label"))}</th><td>{h(a.get("value"))}</td></tr>' for a in m["listed_attributes"]) + "</tbody></table></div>")
        if methods:
            b.append('<h2 id="methods">Cleaning methods</h2>')
            b.append(self.methods_table(methods, methods_i))
        if converts:
            b.append("<h2>Conversion kits</h2>")
            b.append(self.converts_table(here, converts))
        ct = self.consumables_table(here, cons, cons_i)
        if ct:
            b.append('<h2 id="consumables">Consumables</h2>'); b.append(ct)
        pt = self.parts_table(parts, parts_i)
        if pt:
            b.append('<h2 id="parts">Parts</h2>'); b.append(pt)
        b.append(features.model_consumable_links(self, here, m))
        b.append(features.model_compare_links(self, here, m))
        at = self.attachments_table(atts, atts_i)
        if at:
            b.append("<h2>Attachments</h2>"); b.append(at)
        fb = self.fit_block(here, fit, fit_i)
        if fb:
            b.append("<h2>Fittings</h2>"); b.append(fb)
        b.append(self.part_listing_section(here, m["id"], list(cons or []) + list(parts or [])))
        b.append(self.recall_section(here, m["id"]))
        ib = self.issues_block(issues, issues_i)
        if ib:
            b.append('<h2 id="issues">Troubleshooting</h2>'); b.append(ib)
        mb = self.maint_block(maint, maint_i)
        if mb:
            b.append('<h2 id="maintenance">Maintenance</h2>'); b.append(mb)
        lin = self.lineage_block(here, m["id"])
        if lin:
            b.append('<h2 id="links">Brand, maker and technology links</h2>'); b.append(lin)
        if m.get("todo"):
            b.append('<h2 id="gaps">Open gaps</h2><p class="muted">What the sources used so far do not tell us.</p><ul>' + "".join(f"<li>{h(t)}</li>" for t in m["todo"]) + "</ul>")
        if fam:
            b.append(self.videos_block(here, "model", m["id"], also=[(f'From the family page ({self.a(here, "family", fam["id"])})', self.wiki["videos"].get(("family", fam["id"])))]))
        else:
            b.append(self.videos_block(here, "model", m["id"]))
        b.append('<h2 id="sources">Sources</h2>')
        b.append(self.sources_block(m.get("sources")) or '<p class="muted">No sources listed.</p>')
        if inherit:
            b = [x.replace('<p class="inherit-note">Inherited from the family page.</p>', '') for x in b]
        self._cats = self._cats_pending
        self.write(here, m.get("name") or m["id"], "".join(b), [
            ("index.html", "Home"), ("brands/index.html", "Brands"),
            (page_path("brand", m.get("brand")), brand_name(m.get("brand"))),
            (None, m.get("name")),
        ])

    # spec keys used in the lead, in priority order: (key, phrase template); {v} is the inline value with its citation
    LEAD_SPECS = [
        ("motor_power_w", "a rated power of {v}"), ("air_watts", "{v} of air power"), ("motor_current_a", "a motor current of {v}"),
        ("window_grip_lab_max_pa", "a lab maximum of {v} for the fan suction that holds the robot to the glass"),
        ("suction_pa", "suction of {v}"), ("battery", "a battery described as {v}"), ("runtime_min", "a run time of up to {v}"),
        ("weight_lb", "a weight of {v}"), ("weight_kg", "a weight of {v}"), ("cleaning_width_in", "a cleaning width of {v}"),
        ("cleaning_path", "a cleaning path of {v}"), ("cord_length_ft", "a cord length of {v}"), ("operating_radius_ft", "an operating radius of {v}"), ("charge_time_h", "a charge time of {v}"), ("water_lift_in", "{v} of water lift"), ("airflow_cfm", "airflow of {v}"), ("sound_dba", "a noise level of {v}"), ("bag_capacity", "a bag capacity of {v}"),
        ("dust_cup_capacity", "a dust-bin capacity of {v}"), ("bin_capacity", "a bin capacity of {v}"),
        ("tank_capacity_gal", "a tank capacity of {v}"), ("peak_hp", "{v} peak horsepower"), ("coverage_sqft", "a rating for homes up to {v}"),
        ("water_tank_capacity", "a water tank of {v}"), ("clean_tank_capacity", "a clean-water tank of {v}"),
    ]
    KIND_PHRASE = {"upright": "upright vacuum cleaner", "canister": "canister vacuum cleaner", "stick": "stick vacuum cleaner",
                   "handheld": "handheld vacuum cleaner", "robot": "robot vacuum cleaner", "central": "central vacuum system component",
                   "wet_dry": "wet/dry vacuum", "backpack": "backpack vacuum cleaner", "sweeper": "sweeper"}

    def inline_claim(self, c) -> str:
        """value + footnote marker for running prose (claim() is a block element)"""
        unit = c.get("unit"); v = features.claim_text(c.get("v"))
        val = h(v) + (f"\u00a0{h(unit)}" if unit and str(unit).strip().lower() not in v.lower() else "")
        extra = self.passage(c)
        conf = c.get("conf")
        tail = f' <span class="conf conf-{h(conf)}" title="Confidence: {h(conf)}">{h(conf)}</span>' if conf and conf != "high" and not c.get("method") else ""
        return f'<span class="val">{val}</span>' + self.cite(c.get("src"), c.get("loc"), "".join(extra)) + tail

    def model_kind_phrase(self, m, cons, specs) -> str:
        t, st = m.get("type"), m.get("subtype")
        if t == "robot":
            basis = m.get("type_basis") or {}
            form = str(basis.get("v") or "").strip().casefold()
            if form == "window cleaning robot":
                return form
            # Some identity-only sources say "robot" for window cleaners and floor washers too.
            if not st and form in ("robot", "robotic"):
                description = f"{m.get('name') or ''} {basis.get('quote') or ''}".casefold()
                pickup = {"suction_pa", "bin_capacity", "dust_cup_capacity"}.intersection(specs or {})
                if not pickup and "vacuum" not in description and "robovac" not in description:
                    return "cleaning robot"
        if st == "robot_vacuum_mop": return "robot vacuum and mop"
        if st == "power_unit": return "central vacuum power unit"
        if t == "wet_dry" and str(features.cval((specs or {}).get("power_configuration"))).casefold() == "corded/cordless":
            return "wet/dry vacuum with corded and cordless operation"
        if st == "commercial" and t == "upright": base = "commercial upright vacuum cleaner"
        elif st and st not in (t, "robot_vacuum", "commercial"): base = subtype_singular(st).lower()
        else: base = self.KIND_PHRASE.get(t) or type_singular(t)
        if t in ("upright", "canister") and "commercial" not in base:
            if any((c.get("kind") == "bag") for c in cons or []): base = "bagged " + base
            elif (specs or {}).get("dust_cup_capacity") and not any(c.get("kind") == "bag" for c in cons or []): base = "bagless " + base
        return base

    def model_summary(self, m, fam, specs, cons, parts, issues, maint) -> str:
        """Lead paragraph built only from sourced fields on the page (no new facts): what the machine is, its family,
        model number, years when a source dates it, headline specs and bag, each value with its footnote."""
        here = page_path("model", m["id"])
        tier = self.tier(m)
        name = m.get("name") or m["id"]
        kind = self.model_kind_phrase(m, cons, specs)
        art = "an" if kind[:1].lower() in "aeiou" else "a"
        bname = brand_name(m.get("brand"))
        lead_name = name if name.lower().startswith(("the ",)) else name
        out = [f'The <b>{h(lead_name)}</b> is {art} {h(kind)} sold under the {self.a(here, "brand", m.get("brand"), bname)} brand.']
        mn = m.get("model_number") or {}
        mnv = str(mn.get("v") or "")
        compact = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
        if mnv and compact(mnv) not in compact(name):
            out.append(f" Its model number is {self.inline_claim(mn)}.")
        if fam and len(fam.get("models") or []) > 1:
            n = len(fam["models"])
            out.append(f' It is one of {n} models in the {self.a(here, "family", fam["id"])} family covered here.')
        yrs = m.get("years") or (fam.get("years") if m.get("inherit_from_family") else None)
        if yrs:
            yv = str(yrs.get("v"))
            verb = "It was made" if re.search(r"\d{4}\s*[-\u2013]\s*(\d{4}|present)", yv) else "It was introduced"
            out.append(f" {verb} in {self.inline_claim(yrs)}." if verb == "It was introduced" else f" {verb} {self.inline_claim(yrs)}.")
        picks = []
        # Use spare slots for newly eligible runtimes with source notes. Preserve
        # existing measurements when the two- or four-figure lead is full.
        priority = self.LEAD_SPECS
        if ((specs or {}).get("runtime_min") or {}).get("note"):
            priority = sorted(priority, key=lambda pair: pair[0] == "runtime_min")
        for k, tpl in priority:
            c = (specs or {}).get(k)
            if not c or features.is_doubtful(c) or len(str(c.get("v"))) > 32 or "/" in str(c.get("v")): continue
            if k == "weight_kg" and (specs or {}).get("weight_lb"): continue
            # Keep a qualified reading beside its note, never as a bare number in the lead.
            if self.reading_condition(k, c): continue
            if k == "runtime_min" and re.search(r"(?i) x |[-–—]|\bto\b", str(c.get("v"))): continue
            if k in ("air_watts", "motor_current_a") and (specs or {}).get("motor_power_w"): continue
            picks.append(tpl.format(v=self.inline_claim(c)))
            if len(picks) >= (4 if tier == "A" else 2): break
        if picks:
            lst = picks[0] if len(picks) == 1 else ", ".join(picks[:-1]) + " and " + picks[-1]
            who = "The manufacturer's product page lists" if tier == "B" else "The cited manufacturer documents give"
            out.append(f" {who} {lst}.")
        if tier == "A":
            bag = next((c for c in cons or [] if c.get("kind") == "bag" and (c.get("bag_type") or c.get("part_number") or c.get("type_code"))), None)
            if bag:
                if bag.get("bag_type"):
                    _bl = strip_tags(self.a(here, 'bag_type', bag['bag_type']))
                    s2 = f" It takes {'' if _bl.lower().startswith(bname.lower()) else h(bname) + ' '}{self.a(here, 'bag_type', bag['bag_type'])} bags"
                elif bag.get("type_code"):
                    s2 = f" It takes {h(bname)} type {self.inline_claim(bag['type_code'])} bags"
                else:
                    s2 = " Its dust bag"
                if bag.get("part_number"):
                    if features.store_number(bag["part_number"]):
                        s2 = f' {h(bag["name"])} is listed under store number ' + self.inline_claim(bag["part_number"])
                    else:
                        s2 += (", part number " if s2.endswith("bags") else " is part number ") + self.inline_claim(bag["part_number"])
                out.append(s2 + ".")
        if tier != "B" and not picks:
            have = [w for w, x in (("replacement parts", any(c.get("part_number") for c in list(cons or []) + list(parts or []))), ("troubleshooting", issues), ("maintenance", maint)) if x]
            if have:
                out.append(" This page also covers " + (have[0] if len(have) == 1 else ", ".join(have[:-1]) + " and " + have[-1]) + ".")
            elif any((specs or {}).values()):
                out.append(' See the <a href="#specs">specifications</a> and their sources.')
            elif m.get("listed_attributes"):
                out.append(' See the <a href="#specs">attributes listed by the manufacturer</a>.')
            else:
                out.append(" No specifications have been added to this page yet.")
        return f'<p class="summary">{"".join(out)}</p>'

    def family_page(self, f):
        here = page_path("family", f["id"])
        b = [f'<h1>{h(f.get("name"))} <span class="kind-label">family</span></h1>']
        b.append(self.badges((f.get("status"), f.get("status")), ("type", "mixed types" if f.get("type") == "mixed" else type_singular(f.get("type"))), ("type", subtype_singular(f.get("subtype"))) if f.get("subtype") and f.get("subtype") != f.get("type") else None))
        if len(f.get("models") or []) == 1:
            only = f["models"][0]
            _shared = any(nonempty_list(f.get(k)) for k in ("consumables", "parts", "issues", "maintenance", "attachments")) or any(v for v in (f.get("specs") or {}).values())
            b.append(f'<p class="inherit-note">This family has one model page so far: {self.a(here, "model", only)}.' + (" Shared specs and parts from the family manual are shown on that page too." if _shared else " Everything we have sourced is on that page.") + '</p>')
        b.append(f'<div class="meta-row"><div>Brand: {self.a(here, "brand", f.get("brand"))}</div>')
        if f.get("years"):
            b.append(f'<div>Years: {self.claim(f["years"])}</div>')
        b.append("</div>")
        b.append(self.images_block(here, "family", f["id"]))
        if f.get("summary") and not (len(f.get("models") or []) == 1 and f["summary"].startswith("Each model page in this family")):
            b.append(f'<p class="lede">{h(f["summary"])}</p>')
        models = f.get("models") or []
        b.append(f"<h2>Models in this family ({len(models)})</h2><ul class=\"cols\">")
        for mid in models:
            md = self.wiki["models"].get(mid) or {}
            stt = md.get("status")
            extra = f' <span class="badge {h(stt)}" title="{h(STATUS_INFO.get(stt, ""))}">{h(stt)}</span>' if stt else ""
            if f.get("type") == "mixed" and md.get("type"):
                extra += f' <span class="muted">{h(type_singular(md["type"]))}</span>'
            b.append(f"<li>{self.a(here, 'model', mid)}{extra}</li>")
        b.append("</ul>")
        if f.get("covered_model_numbers"):
            b.append("<h2>Covered model numbers</h2><ul>")
            for c in f["covered_model_numbers"]:
                b.append(f"<li>{self.claim(c)}</li>")
            b.append("</ul>")
        if any(v for v in (f.get("specs") or {}).values()):
            b.append("<h2>Specs</h2>")
            b.append(self.spec_table(f.get("specs") or {}))
        if f.get("cleaning_methods"):
            b.append("<h2>Cleaning methods</h2>"); b.append(self.methods_table(f["cleaning_methods"]))
        if f.get("converts_with"):
            b.append("<h2>Conversion kits</h2>"); b.append(self.converts_table(here, f["converts_with"]))
        ct = self.consumables_table(here, f.get("consumables"))
        if ct:
            b.append('<h2 id="consumables">Consumables</h2>'); b.append(ct)
        pt = self.parts_table(f.get("parts"))
        if pt:
            b.append('<h2 id="parts">Parts</h2>'); b.append(pt)
        b.append(features.family_consumable_links(self, here, f))
        at = self.attachments_table(f.get("attachments"))
        if at:
            b.append("<h2>Attachments</h2>"); b.append(at)
        fb = self.fit_block(here, f.get("fit"))
        if fb:
            b.append("<h2>Fittings</h2>"); b.append(fb)
        ib = self.issues_block(f.get("issues"))
        if ib:
            b.append('<h2 id="issues">Troubleshooting</h2>'); b.append(ib)
        mb = self.maint_block(f.get("maintenance"))
        if mb:
            b.append('<h2 id="maintenance">Maintenance</h2>'); b.append(mb)
        lin = self.lineage_block(here, f["id"])
        if lin:
            b.append("<h2>Brand, maker and technology links</h2>"); b.append(lin)
        if f.get("todo"):
            b.append("<h2>Open gaps</h2><ul>" + "".join(f"<li>{h(t)}</li>" for t in f["todo"]) + "</ul>")
        b.append(self.videos_block(here, "family", f["id"]))
        b.append("<h2>Sources</h2>")
        b.append(self.sources_block(f.get("sources")) or '<p class="muted">This grouping page has no document of its own; each model page lists its own manual.</p>')
        self._cats = [self.a(here, "brand", f.get("brand"), brand_name(f.get("brand")) + " models")] + ([self.a(here, "category", f.get("type"), type_label(f.get("type")))] if f.get("type") in self.wiki["categories"] else [])
        self.write(here, (f.get("name") or f["id"]) + " (family)", "".join(b), [
            ("index.html", "Home"), ("brands/index.html", "Brands"), (page_path("brand", f.get("brand")), brand_name(f.get("brand"))),
            (None, f.get("name")),
        ])

    def brand_page(self, brand: str):
        here = page_path("brand", brand)
        models = [m for m in self.wiki["models"].values() if m.get("brand") == brand]
        fams = [f for f in self.wiki["families"].values() if f.get("brand") == brand]
        chems = [c for c in self.wiki["chemicals"].values() if c.get("brand") == brand]
        bags = [c for c in self.wiki["bags"].values() if c.get("brand") == brand]
        models.sort(key=lambda m: m.get("name") or "")
        fams.sort(key=lambda f: f.get("name") or "")
        mfr = self.mfr_for_brand(brand)
        b = [f"<h1>{h(brand_name(brand))}</h1>"]
        if mfr:
            b.append(f'<p>Company page: {self.a(here, "manufacturer", mfr["id"])}</p>')
        b.append(self.images_block(here, "brand", brand))
        by_type = collections.Counter(m.get("type") for m in models)
        st = collections.Counter(m.get("status") for m in models)
        tc = collections.Counter(self.tier(m) for m in models)
        known = [k for k in self.wiki["known"].values() if k.get("brand") == brand]
        b.append(f'<p class="lede">{count_label(len(models), "model page")} ({st.get("full", 0)} full, {st.get("partial", 0)} partial, {st.get("stub", 0)} stub) in {count_label(len(fams), "family", "families")}.</p>')
        tiers_line = f'{tc.get("A", 0)} quote-checked, {tc.get("B", 0)} auto-extracted from the maker\'s product pages (not checked against a manual)'
        if known:
            tiers_line += f'. See <a href="{h(rel(here, "known/" + brand + ".html"))}" rel="nofollow">{count_label(len(known), "known model number")}</a> without a full page'
        b.append(f'<p class="muted">{tiers_line}.</p>')
        b.append(self.tier_filter(models))
        b.append('<nav class="toc" aria-label="Types">' + " ".join(f'<a href="#t-{h(t)}">{h(type_label(t))} ({n})</a>' for t, n in sorted(by_type.items())) + "</nav>")
        fam_multi = [f for f in fams if len(f.get("models") or []) > 1]
        if fam_multi:
            b.append("<h2>Families</h2><p class=\"muted\">Groups of models that share a manual or a model-number series.</p><ul class=\"cols\">")
            for f in fam_multi:
                b.append(f'<li>{self.a(here, "family", f["id"])} <span class="muted">{len(f.get("models") or [])} models</span></li>')
            b.append("</ul>")
        for t in sorted(by_type):
            b.append(f'<h2 id="t-{h(t)}">{h(type_label(t))}</h2><ul class="cols">')
            for m in [x for x in models if x.get("type") == t]:
                sub = f' <span class="muted">{h(subtype_singular(m["subtype"]).lower())}</span>' if m.get("subtype") and m.get("subtype") != t else ""
                b.append(self.model_li(here, m, sub))
            b.append("</ul>")
        if chems:
            b.append("<h2>Chemicals</h2><ul>" + "".join(f'<li>{self.a(here, "chemical", c["id"])}</li>' for c in chems) + "</ul>")
        if bags:
            b.append("<h2>Bag types</h2><ul>" + "".join(f'<li><a href="{h(rel(here, page_path("bag_type", c["id"])))}">{h(brand_name(c.get("brand")))} bag type {h(c.get("code") or c["id"])}</a></li>' for c in bags) + "</ul>")
        # lineage for this brand's pages
        ids = {x["id"] for x in models + fams}
        edges = [e for e in self.wiki["lineage"] if e.get("from") in ids]
        if edges:
            b.append("<h2>Brand, maker and technology links</h2>")
            b.append(f'<p class="muted">How many of this brand\'s pages link to each company or technology ({len(edges)} links in total, each with a quote on the model page).</p>')
            targets = collections.Counter((e.get("rel"), e.get("to")) for e in edges)
            b.append("<ul>" + "".join(
                f'<li>{h(words(rel))} → {(self.a(here, "manufacturer", to) if rel != "design_lineage" else self.a(here, "tech_milestone", to))} ({n})</li>'
                for (rel, to), n in sorted(targets.items(), key=lambda kv: -kv[1])
            ) + "</ul>")
        b.append(self.videos_block(here, "brand", brand))
        self._cats = [f'<a href="{h(rel(here, "brands/index.html"))}">Brands</a>'] + ([self.a(here, "manufacturer", mfr["id"])] if mfr else [])
        self.write(here, brand_name(brand) + " (brand)", "".join(b), [("index.html", "Home"), ("brands/index.html", "Brands"), (None, brand_name(brand))])

    def category_page(self, cat: str):
        here = page_path("category", cat)
        models = [m for m in self.wiki["models"].values() if m.get("type") == cat]
        models.sort(key=lambda m: (m.get("brand") or "", m.get("name") or ""))
        label, desc = TYPE_INFO.get(cat, (words(cat).title(), ""))
        brands = collections.Counter(m.get("brand") for m in models)
        tc = collections.Counter(self.tier(m) for m in models)
        b = [f"<h1>{h(label)}</h1>", f'<p class="lede">{h(desc)} {count_label(len(models), "model page")} from {count_label(len(brands), "brand")}.</p>']
        if tc.get("B"):
            b.append(f'<p class="muted">{tc.get("A", 0)} quote-checked, {tc.get("B", 0)} auto-extracted (not checked against a manual).</p>')
        b.append(features.category_extras(self, here, cat, models))
        b.append(self.tier_filter(models))
        by_sub = collections.defaultdict(list)
        for m in models:
            by_sub[m.get("subtype") or "—"].append(m)
        other = "General uprights" if cat == "upright" else "Other"
        subs = sorted(by_sub.items(), key=lambda kv: (cat != "upright" or kv[0] != "—", kv[0]))  # uprights: the general list first, commercial after
        slab = lambda sub: subtype_label(sub) if sub != "—" else other
        if len(by_sub) > 1:
            b.append('<nav class="toc" aria-label="Subtypes">' + " ".join(f'<a href="#s-{h(sub)}">{h(slab(sub))} ({len(g)})</a>' for sub, g in subs) + "</nav>")
        for sub, group in subs:
            if len(by_sub) > 1 or sub not in ("—", cat):
                b.append(f'<h2 id="s-{h(sub)}">{h(slab(sub))}</h2>')
            b.append('<ul class="cols">')
            for m in group:
                b.append(self.model_li(here, m))
            b.append("</ul>")
        self._cats = [f'<a href="{h(rel(here, "categories/index.html"))}">Machine types</a>']
        self.write(here, label, "".join(b), [("index.html", "Home"), ("categories/index.html", "Machine types"), (None, label)])

    def manufacturer_page(self, m):
        here = page_path("manufacturer", m["id"])
        b = [f'<h1>{h(m.get("name"))}</h1>']
        b.append(self.images_block(here, "manufacturer", m["id"]))
        if m.get("aka"):
            b.append('<p class="muted">Also: ' + ", ".join(h(x) for x in m["aka"]) + "</p>")
        if m.get("summary"):
            b.append(f"<p>{h(m['summary'])}</p>")
        b.append('<div class="table-wrap"><table>')
        b.append(f"<tr><th>Founded</th><td>{self.claim(m.get('founded'))}</td></tr>")
        b.append(f"<tr><th>Founders</th><td>{self.claim(m.get('founders'))}</td></tr>")
        b.append(f"<tr><th>Headquarters</th><td>{self.claim(m.get('hq'))}</td></tr>")
        b.append("</table></div>")
        if m.get("brands_in_wiki"):
            b.append("<h2>Brands in this wiki</h2><ul>" + "".join(
                f"<li>{self.a(here, 'brand', br, brand_name(br))}</li>" for br in m["brands_in_wiki"]
            ) + "</ul>")
        if m.get("relations"):
            b.append("<h2>Relations</h2><div class=\"table-wrap\"><table><thead><tr><th>Relation</th><th>Target</th><th>Date</th><th>Event</th><th>Claim</th></tr></thead><tbody>")
            for r in m["relations"]:
                b.append(
                    "<tr>"
                    f"<td>{h(words(r.get('rel')))}</td>"
                    f"<td>{self.a(here, 'manufacturer', r.get('target'))}</td>"
                    f"<td>{h(r.get('date') or '')}</td>"
                    f"<td>{self.a(here, 'history_event', r.get('event')) if r.get('event') else ''}</td>"
                    f"<td>{self.claim(r.get('claim'))}</td>"
                    "</tr>"
                )
            b.append("</tbody></table></div>")
        if m.get("key_dates"):
            b.append("<h2>Key dates</h2><ul>")
            for k in m["key_dates"]:
                b.append(f'<li><span class="muted">{h(k.get("date"))}</span> — {self.a(here, "history_event", k.get("event"))}</li>')
            b.append("</ul>")
        lin = self.lineage_block(here, m["id"])
        if lin:
            b.append("<h2>Machine pages linked to this company</h2>"); b.append(lin)
        if m.get("gaps"):
            b.append("<h2>Gaps</h2><ul>" + "".join(f"<li>{h(g)}</li>" for g in m["gaps"]) + "</ul>")
        b.append("<h2>Sources</h2>"); b.append(self.sources_block(m.get("sources")))
        self.write(here, (m.get("name") or m["id"]) + " (company)", "".join(b), [
            ("index.html", "Home"), ("manufacturers/index.html", "Companies"), (None, m.get("name")),
        ])

    def event_page(self, e):
        here = page_path("history_event", e["id"])
        d = e.get("date") or {}
        when = d.get("start") or ""
        if d.get("end"):
            when += f"–{d['end']}"
        b = [f'<h1>{h(e.get("title"))}</h1>']
        b.append(self.badges(
            (e.get("date_status"), e.get("date_status")),
            words(e.get("type")),
            words(e.get("subtype")) if e.get("subtype") else None,
        ))
        b.append(f'<div class="meta-row"><div>Date: {h(when)} ({h(d.get("precision"))})</div></div>')
        b.append(self.images_block(here, "history_event", e["id"]))
        b.append(f'<p>{h(e.get("description"))}</p>')
        b.append("<h2>Date claims</h2><ul>" + "".join(f"<li>{self.claim(c)}</li>" for c in e.get("date_claims") or []) + "</ul>")
        if e.get("claims"):
            b.append("<h2>Claims</h2><ul>" + "".join(f"<li>{self.claim(c)}</li>" for c in e["claims"]) + "</ul>")
        b.append(self.disputes_block(e.get("disputes")))
        if e.get("manufacturers"):
            b.append("<h2>Manufacturers</h2><ul>" + "".join(f'<li>{self.a(here, "manufacturer", i)}</li>' for i in e["manufacturers"]) + "</ul>")
        if e.get("tech"):
            b.append("<h2>Technology</h2><ul>" + "".join(f'<li>{self.a(here, "tech_milestone", i)}</li>' for i in e["tech"]) + "</ul>")
        if e.get("notes"):
            b.append("<h2>Notes</h2><ul>" + "".join(f"<li>{h(n)}</li>" for n in e["notes"]) + "</ul>")
        b.append("<h2>Sources</h2>"); b.append(self.sources_block(e.get("sources")))
        self._cats = [f'<a href="{h(rel(here, "history.html"))}">History of the vacuum cleaner</a>'] + [self.a(here, "manufacturer", i) for i in (e.get("manufacturers") or [])]
        self.write(here, e.get("title") or e["id"], "".join(b), [
            ("index.html", "Home"), ("history.html", "History"), (None, e.get("title")),
        ])

    def tech_page(self, t):
        here = page_path("tech_milestone", t["id"])
        b = [f'<h1>{h(t.get("technology"))}</h1>']
        b.append(self.images_block(here, "tech_milestone", t["id"]))
        if t.get("description"):
            b.append(f"<p>{h(t['description'])}</p>")
        fk = t.get("first_known") or {}
        b.append("<h2>First known (in sources used here)</h2>")
        b.append(f'<p>Event: {self.a(here, "history_event", fk.get("event"))}</p>')
        b.append(self.claim(fk.get("claim")))
        if t.get("predecessors"):
            b.append("<h2>Predecessors</h2><ul>" + "".join(f'<li>{self.a(here, "tech_milestone", i)}</li>' for i in t["predecessors"]) + "</ul>")
        if t.get("successors"):
            b.append("<h2>Successors</h2><ul>" + "".join(f'<li>{self.a(here, "tech_milestone", i)}</li>' for i in t["successors"]) + "</ul>")
        if t.get("events"):
            b.append("<h2>Events</h2><ul>" + "".join(f'<li>{self.a(here, "history_event", i)}</li>' for i in t["events"]) + "</ul>")
        if t.get("evolution"):
            b.append("<h2>Evolution (editorial)</h2><ul>")
            for ev in t["evolution"]:
                b.append(f'<li>{self.a(here, "history_event", ev.get("event"))} — {h(ev.get("note"))}</li>')
            b.append("</ul>")
        b.append(self.disputes_block(t.get("disputes")))
        lin = self.lineage_block(here, t["id"])
        if lin:
            b.append("<h2>Machines linked to this technology</h2>"); b.append(lin)
        b.append(self.videos_block(here, "tech_milestone", t["id"]))
        b.append("<h2>Sources</h2>"); b.append(self.sources_block(t.get("sources")))
        self._cats = [f'<a href="{h(rel(here, "tech/index.html"))}">Technologies</a>']
        self.write(here, t.get("technology") or t["id"], "".join(b), [
            ("index.html", "Home"), ("tech/index.html", "Tech"), (None, t.get("technology")),
        ])

    def chemical_page(self, c):
        here = page_path("chemical", c["id"])
        b = [f'<h1>{h(c.get("name"))}</h1>']
        b.append(self.badges(words(c.get("consumable_kind")), c.get("heat"), c.get("region")))
        b.append(f'<p>Brand: {self.a(here, "brand", c.get("brand"))}</p>')
        if c.get("method"):
            b.append("<h2>Methods</h2>"); b.append(self.methods_table(c["method"]))
        if c.get("chemical_for"):
            b.append("<h2>Stated for</h2><ul>")
            for link in c["chemical_for"]:
                tg = link.get("target") or ""
                if tg.startswith("brand:"):
                    target = self.a(here, "brand", tg.split(":", 1)[1])
                elif tg in self.wiki["models"]:
                    target = self.a(here, "model", tg)
                elif tg in self.wiki["families"]:
                    target = self.a(here, "family", tg)
                else:
                    target = h(words(tg))
                b.append(f"<li>{target} {self.ref_list([link['ref']] if link.get('ref') else [])}</li>")
            b.append("</ul>")
        if c.get("notes"):
            b.append("<h2>Notes</h2><ul>" + "".join(f"<li>{h(n)}</li>" for n in c["notes"]) + "</ul>")
        b.append("<h2>Sources</h2>"); b.append(self.sources_block(c.get("sources")))
        self.write(here, c.get("name") or c["id"], "".join(b), [
            ("index.html", "Home"), ("chemicals/index.html", "Chemicals"), (None, c.get("name")),
        ])

    def bag_page(self, bag):
        here = page_path("bag_type", bag["id"])
        users = list({u["id"]: u for u in self.wiki["bag_users"].get(bag["id"]) or []}.values())
        bname = strip_tags(self.a(here, "brand", bag.get("brand")))
        b = [f'<h1>{h(bname)} bag type {h(bag.get("code") or bag["id"])}</h1>']
        pn = bag.get("part_numbers") or []
        lead = (f'<p class="summary lead-p"><strong>{h(bname)} bag type {h(bag.get("code") or bag["id"])}</strong> is a dust-bag code used by '
                f'{self.a(here, "brand", bag.get("brand"))} vacuum cleaners.')
        if pn: lead += f' The cited {h(bname)} documents give {len(pn)} part number{"s" if len(pn) != 1 else ""} for it.'
        if users: lead += f' {len(users)} model or family page{"s" if len(users) != 1 else ""} on this wiki cite a document naming this bag.'
        else: lead += ' No model page here cites a document naming this bag yet.'
        b.append(lead + '</p>')
        if pn:
            b.append("<h2>Part numbers</h2><ul>" + "".join(
                f"<li>{self.claim(c)}" + (f' <span class="muted">({h(c["note"])})</span>' if c.get("note") else "") + "</li>" for c in pn) + "</ul>")
        if bag.get("notes") and not bag["notes"].startswith("Hub page:"):
            b.append(f'<h2>Notes</h2><p>{h(bag["notes"])}</p>')
        if users:
            b.append("<h2>Used by</h2><ul>")
            for u in users:
                kind = "model" if u.get("kind") == "model" else "family"
                b.append(f"<li>{self.a(here, kind, u['id'])}</li>")
            b.append("</ul>")
        b.append("<h2>Sources</h2>"); b.append(self.sources_block(bag.get("sources")))
        self.write(here, f"{bname} bag type {bag.get('code') or bag['id']}", "".join(b), [
            ("index.html", "Home"), ("bags/index.html", "Bag types"), (None, bag.get("code")),
        ])

    def cluster_page(self, c):
        here = page_path("spec_cluster", c["id"])
        b = [
            f'<h1>{h(c.get("name"))}</h1>',
            '<div class="callout"><strong>Unverified cluster.</strong> Specs below are seller-claimed listings, not OEM-verified facts. Conflicts are kept, not resolved.</div>',
            self.badges(("unverified", "accuracy: unverified"), (c.get("status"), c.get("status")), words(c.get("type"))),
        ]
        if c.get("oem"):
            b.append(f'<p>Alleged OEM: {h((c["oem"] or {}).get("name"))}</p>')
            b.append(self.ref_list((c.get("oem") or {}).get("refs")))
        b.append("<h2>Alias labels</h2><ul>")
        for a in c.get("alias_labels") or []:
            b.append(f'<li><strong>{h(a.get("label"))}</strong> seller model {h(a.get("seller_model"))} · retrieved {h(a.get("retrieved"))} · {self.source_anchor(a.get("src"))}</li>')
        b.append("</ul>")
        b.append("<h2>Identity evidence</h2>")
        for ev in c.get("identity_evidence") or []:
            b.append(f'<div class="card"><h3>{h(words(ev.get("basis")))}</h3><p>{h(ev.get("detail"))}</p>{self.ref_list(ev.get("refs"))}</div>')
        b.append("<h2>Specs as listed (seller-claimed)</h2>")
        for key, vals in (c.get("specs_as_listed") or {}).items():
            b.append(f"<h3>{h(spec_label(key))}</h3>")
            for v in vals or []:
                b.append(self.claim(v))
        b.append("<h2>Sources</h2>"); b.append(self.sources_block(c.get("sources")))
        self.write(here, c.get("name") or c["id"], "".join(b), [
            ("index.html", "Home"), ("unverified.html", "Unverified"), (None, c.get("name")),
        ])

    def home(self):
        here = "index.html"
        ms = self.wiki["models"].values()
        n_models = len(self.wiki["models"])
        st = collections.Counter(m.get("status") for m in ms)
        L = lambda t: h(rel(here, t))
        b = [
            "<h1>Vacuum Wiki</h1>",
            '<div class="mp-welcome"><p class="mp-welcome-title">Welcome to Vacuum Wiki</p>'
            '<p>A reference on vacuum cleaners, carpet cleaners and floor machines: specifications, bags and filters, part numbers, '
            'troubleshooting, maintenance and history. Sources include manuals, manufacturer websites and safety notices. Each value cites its source. '
            'A value no source gives is left blank.</p>'
            f'<p class="mp-stats"><a href="{L("all.html")}">{n_models} model pages</a> · {len(self.wiki["families"])} families · '
            f'<a href="{L("brands/index.html")}">{len(self.wiki["brands"])} brands</a> · <a href="{L("manufacturers/index.html")}">{len(self.wiki["manufacturers"])} companies</a></p></div>',
            '<div class="mp-cols"><div class="mp-col">',
            '<section class="mp-box"><h2>Machine types</h2><ul class="cols">',
        ]
        for cat in self.wiki["categories"]:
            n = sum(1 for m in ms if m.get("type") == cat)
            b.append(f'<li>{self.a(here, "category", cat, type_label(cat))} <span class="count">({n})</span></li>')
        b.append("</ul></section>")
        b.append('<section class="mp-box"><h2>Reference desk</h2><ul>'
                 f'<li><a href="{L("search.html")}">Search</a> by name, model number or part number (for example FELIX, 7029AM, HEPA).</li>'
                 f'<li><a href="{L("find.html")}">Identify a machine</a> by type, brand, power source and bag type.</li>'
                 f'<li><a href="{L("guides/index.html")}">Troubleshooting and maintenance</a> by topic and model, with sources.</li>'
                 f'<li><a href="{L("parts.html")}">Parts finder</a> and <a href="{L("consumables/index.html")}">bags, belts and filters</a> by part number.</li>'
                 f'<li><a href="{L("compare.html")}">Compare</a> the sourced specifications of two machines.</li>'
                 f'<li><a href="{L("recalls.html")}">Safety recalls</a> affecting models covered here, with the official notice.</li>'
                 f'<li><a href="{L("fittings.html")}">Fitting chart</a> for hose, wand and tool ends.</li>'
                 "</ul></section>")
        b.append('<section class="mp-box howto"><h2>Reading a page</h2><ul>'
                 f'<li>Page status is <i>full</i>, <i>partial</i> or <i>stub</i>. {h(STATUS_INFO["full"])}</li>'
                 '<li>Bracketed numbers such as <sup class="reference">[1]</sup> link to the reference a value comes from; page numbers refer to the manual. '
                 'Select <i>quote</i> beside a value to read the sentence it was taken from.</li>'
                 '<li>An unlabelled value is stated by the manufacturer for this exact model. <span class="conf conf-medium">medium</span> and <span class="conf conf-low">low</span> '
                 'mark weaker evidence, such as a figure stated for a whole series.</li>'
                 '<li><span class="conf conf-low">doubtful</span> marks a figure the source does state but that does not fit the rest of the evidence, such as watts that do not match amps and volts. The reference note gives the reason.</li>'
                 f'<li><span class="badge tier-b">auto</span> marks values extracted automatically from a manufacturer\'s product page and not yet checked against a manual. <a href="{L("about.html#tiers")}">Tiers</a>.</li>'
                 f'<li>Values not from the manufacturer are labelled and listed under <a href="{L("unverified.html")}">Unverified values</a>.</li>'
                 "</ul></section>")
        b.append('</div><div class="mp-col">')
        b.append('<section class="mp-box"><h2>Brands</h2><ul class="cols">')
        for br in self.wiki["brands"]:
            n = sum(1 for m in ms if m.get("brand") == br)
            b.append(f'<li>{self.a(here, "brand", br)} <span class="count">({n})</span></li>')
        b.append("</ul></section>")
        evs = sorted((e for e in self.wiki["events"].values() if (e.get("date") or {}).get("start")), key=lambda e: str((e.get("date") or {}).get("start")))
        b.append(f'<section class="mp-box"><h2>History</h2><p>{len(self.wiki["events"])} dated events and {len(self.wiki["tech"])} technologies, '
                 f'from the carpet sweeper to the robot vacuum. Earliest entries:</p><ul>'
                 + "".join(f'<li>{h(str((e.get("date") or {}).get("start")))}: {self.a(here, "history_event", e["id"])}</li>' for e in evs[:5])
                 + f'</ul><p><a href="{L("history.html")}">Full timeline</a> · <a href="{L("tech/index.html")}">Technologies</a> · <a href="{L("videos.html")}">Videos</a></p></section>')
        b.append(self.tier_counts_html(here).replace('<section class="card tiers">', '<section class="mp-box tiers">', 1))
        b.append("</div></div>")
        self.write(here, "Home", "".join(b), desc="Sourced reference pages for vacuum cleaners and floor-care machines: specs, bags, part numbers, troubleshooting and history, each value quoted from the manufacturer.")

    # ----------------------------------------------------------- visitor journeys (quality pass 2)
    def _eff(self, m):
        fam = self.wiki["families"].get(m.get("family")) or {}
        inh = bool(m.get("inherit_from_family") and fam)
        specs = merge_specs(m.get("specs"), fam.get("specs"), inh)
        cons, _ = merge_list(m.get("consumables"), fam.get("consumables"), inh)
        parts, _ = merge_list(m.get("parts"), fam.get("parts"), inh)
        issues, _ = merge_list(m.get("issues"), fam.get("issues"), inh)
        return specs, cons or [], parts or [], issues or []

    # ---------------------------------------------------------------- recalls (data/recalls, CPSC API records)
    @staticmethod
    def _ntok(x):
        return re.sub(r"[^a-z0-9]", "", str(x or "").lower())

    def link_recalls(self):
        """page id -> [(recall, basis text)]; recall id -> [(page id, number)]. Exact model number, named series prefix, or explicit page link."""
        self.recalls_for = collections.defaultdict(list)
        self.recall_hits = collections.defaultdict(list)
        idx = collections.defaultdict(set)
        pages = list(self.wiki["models"].values()) + list(self.wiki["known"].values())
        for d in pages:
            for n in [(d.get("model_number") or {}).get("v")] + list((d.get("auto") or {}).get("skus") or []):
                if n: idx[self._ntok(n)].add(d["id"])
        for r in sorted(self.wiki["recalls"].values(), key=lambda x: x.get("date") or "", reverse=True):
            seen = set()
            for e in r.get("models") or []:
                t = self._ntok(e.get("model_number"))
                if e.get("series"):
                    hits = sorted({pid for k, ids in idx.items() if k.startswith(t) for pid in ids})
                    basis = f'the notice names model series {e["model_number"]}'
                else:
                    hits = sorted(idx.get(t, ()))
                    basis = f'the notice lists model number {e["model_number"]}'
                for pid in hits:
                    if (pid, r["id"]) in seen: continue
                    seen.add((pid, r["id"]))
                    self.recalls_for[pid].append((r, basis, e.get("ref")))
                    self.recall_hits[r["id"]].append((pid, e["model_number"]))
            for pg in r.get("pages") or []:
                if (pg["id"], r["id"]) in seen: continue
                seen.add((pg["id"], r["id"]))
                self.recalls_for[pg["id"]].append((r, "the notice names this product; the manufacturer's page gives the recalled model number", pg.get("ref")))
                self.recall_hits[r["id"]].append((pg["id"], None))

    def page_link(self, here, pid, label=None):
        if pid in self.wiki["models"]:
            return self.a(here, "model", pid, label)
        k = self.wiki["known"].get(pid)
        if k:
            return f'<a href="{h(rel(here, "known/" + k["brand"] + ".html"))}#{h(pid)}" rel="nofollow">{h(label or (k.get("model_number") or {}).get("v") or pid)}</a>'
        return h(label or pid)

    @staticmethod
    def listing_link(item):
        """Keep the number's qualification visible next to the product it applies to."""
        link = f'<a href="{h(item["url"])}" rel="noopener noreferrer">{h(item["name"])}</a>'
        note = (item.get("part_number") or {}).get("note")
        return link + (f'<p class="muted">{h(note)}</p>' if note else "")

    def listing_models(self, here, item):
        """Keep the maker's exact wording when there is no matching model page."""
        # A conflicting description can leave only the product title to cite.
        # Show the reason for withholding fit instead of naming a belt as a model.
        if len(item["fits"]) == 1:
            fit = item["fits"][0]
            if fit.get("unlinked") and fit["match"]["v"] == item.get("name"):
                return h(fit["match"].get("note") or "No confirmed fit.")
        return ", ".join(self.page_link(here, fit["model"], fit["match"]["v"])
                         if "model" in fit else h(fit["match"]["v"])
                         for fit in item["fits"])

    @staticmethod
    def already_listed(items, listing, fit):
        """The same model and store record and SKU, or an unnumbered title from that exact catalogue."""
        def record(claim):
            match = re.fullmatch(r"store record (\d+)(?:, fit list)?", claim.get("loc") or "")
            return match[1] if match else None
        sku = listing.get("part_number") or {}
        for part in items:
            code = part.get("part_number") or {}
            if sku:
                if record(sku) and record(sku) == record(code) and sku.get("v") and sku["v"] == code.get("v"):
                    return True
                continue
            # A title alone on a different catalogue can refer to a different kit.
            title = part.get("replacement_name") or {}
            src = fit["match"].get("src")
            if src and src == title.get("src") and record(title) and title.get("v") == listing["name"]:
                return True
            if src and src == code.get("src") and record(code) and part.get("notes") == "Store title: " + listing["name"]:
                return True
        return False

    def part_listing_section(self, here, pid, shown=()):
        rows, repeated = [], []
        for pl, it, f in self.part_fits.get(pid, []):
            if self.already_listed(shown, it, f):
                proof = f["match"]
                number = self.order_number(it["part_number"]) if it.get("part_number") else ""
                repeated.append(f'<li>{self.listing_link(it)} {number} <q>{h(proof["quote"])}</q> '
                                f'{self.source_anchor(proof["src"], proof.get("loc"))}</li>')
            else:
                rows.append((pl, it, f))
        evidence = ('<details><summary>Store listings for parts shown above</summary>'
                    '<p class="muted">Automatically matched to this model from the manufacturer’s catalogue. '
                    'These matches have not been checked against a manual.</p><ul>' + "".join(repeated) + '</ul></details>') if repeated else ""
        if not rows:
            return evidence
        tr = "".join(f'<tr><td>{self.listing_link(it)}</td><td>{h(words(it.get("category") or "") or "")}</td>'
                     f'<td>{self.order_number(it.get("part_number")) if it.get("part_number") else "<span class=muted>—</span>"}</td>'
                     f'<td><q>{h(f["match"]["quote"])}</q> {self.source_anchor(f["match"]["src"], f["match"].get("loc"))}</td></tr>' for pl, it, f in rows)
        return evidence + ('<h2 id="mfr-parts">Parts the manufacturer lists for this model</h2>'
                '<p class="muted"><span class="badge tier-b">auto-extracted</span> From the manufacturer\'s own store catalogue: each listing below names this model in its title or description '
                '(quoted). The fit is the manufacturer\'s listing; it was not checked against a manual or parts list.</p>'
                f'<div class="table-wrap"><table><thead><tr><th>Listing</th><th>Kind</th><th>Part or store number</th><th>Where it names this model</th></tr></thead><tbody>{tr}</tbody></table></div>')

    def recall_callouts(self, here, pid):
        out = []
        for r, basis, ref in self.recalls_for.get(pid, []):
            comp = " (an accessory or battery sold with this model, not the machine itself)" if r.get("component_only") else ""
            out.append(f'<div class="callout recall" role="alert"><strong>SAFETY RECALL ({h(r["agency"])} {h(r["date"][:4])}){h(comp)}:</strong> {h(r["title"])}. '
                       f'Check the model number and date code before use; details are under <a href="#recalls">Safety recalls</a>.</div>')
        return "".join(out)

    def recall_section(self, here, pid):
        items = self.recalls_for.get(pid, [])
        if not items: return ""
        b = ['<h2 id="recalls">Safety recalls</h2>']
        for r, basis, ref in items:
            b.append('<div class="recall-item">')
            b.append(f'<h3>{h(r["title"])}</h3>')
            b.append(f'<p class="muted">{h(r["agency"])} recall {h(r["recall_number"])}, {h(r["date"])}. Linked because {h(basis)}{(": “" + h(ref["quote"]) + "” " + self.source_anchor(ref["src"], ref.get("loc"))) if ref else ""}.</p>')
            if r.get("component_only"):
                b.append('<p><strong>Covers an accessory or battery sold with the listed models, not the machine itself.</strong></p>')
            b.append("<dl class=\"kv\">")
            b.append(f'<dt>Hazard</dt><dd>“{qfrag(r["hazard"]["quote"])}” {self.source_anchor(r["hazard"]["src"], r["hazard"].get("loc"))}</dd>')
            if r.get("remedy"): b.append(f'<dt>Remedy</dt><dd>“{qfrag(r["remedy"]["quote"])}” {self.source_anchor(r["remedy"]["src"], r["remedy"].get("loc"))}</dd>')
            if r.get("scope"): b.append(f'<dt>Which units</dt><dd>“{qfrag(r["scope"]["quote"])}” {self.source_anchor(r["scope"]["src"], r["scope"].get("loc"))}</dd>')
            if r.get("units"): b.append(f'<dt>Units</dt><dd>{h(r["units"])}</dd>')
            b.append(f'<dt>Official notice</dt><dd><a href="{h(r["url"])}" rel="noopener">{h(r["url"])}</a></dd>')
            b.append("</dl></div>")
        return "".join(b)

    def recalls_page(self):
        here = "recalls.html"
        rows = []
        for m in sorted(self.wiki["models"].values(), key=lambda x: (brand_name(x.get("brand")), x.get("name") or "")):
            for iss in self._eff(m)[3]:
                sym = str(iss.get("symptom") or "")
                if sym.upper().startswith("SAFETY RECALL"):
                    rows.append(f'<tr><td>{h(brand_name(m.get("brand")))}</td><td>{self.a(here, "model", m["id"])}</td><td>{h(sym)}</td><td>{self.ref_list(iss.get("refs"))}</td></tr>')
        recs = sorted(self.wiki["recalls"].values(), key=lambda x: x.get("date") or "", reverse=True)
        n_models = sum(len(r.get("models") or []) for r in recs)
        linked = {pid for r in recs for pid, _ in self.recall_hits.get(r["id"], [])}
        b = ["<h1>Safety recalls</h1>",
             f'<p class="lede">{len(recs)} US recall notices for vacuums, carpet cleaners, steam cleaners and their accessories, taken from the CPSC recall database, '
             f'with {n_models} recalled model numbers. Each model number is quoted from the CPSC record. {len(linked)} pages here carry a recall notice.</p>',
             '<p>Always check the exact model and the serial or date code on the official notice: many recalls cover only some production dates. '
             'This list is what our searches of the CPSC recall API found (product, title and description searches for vacuum, carpet cleaner, steam, sweeper, wet/dry and floor-care brand names), '
             'not a guarantee that nothing is missing. Search the government databases directly: '
             '<a href="https://www.cpsc.gov/Recall-Products/Vacuum-Cleaners">CPSC vacuum cleaner recalls (US)</a>, '
             '<a href="https://recalls-rappels.canada.ca/en">Health Canada recalls</a>, '
             '<a href="https://www.productsafety.gov.au/recalls">ACCC recalls (Australia)</a>, '
             '<a href="https://www.gov.uk/product-safety-alerts-reports-recalls">UK product safety alerts</a>.</p>',
             '<div class="field"><label for="rq">Find a model number</label><input id="rq" type="search" placeholder="e.g. NV652 or 2151" autocomplete="off"></div>']
        trs = []
        for r in recs:
            hits = {}
            for pid, num in self.recall_hits.get(r["id"], []):
                hits.setdefault(self._ntok(num), pid) if num else hits.setdefault("__page__" + pid, pid)
            cells = []
            for e in r.get("models") or []:
                t = self._ntok(e["model_number"]); pid = hits.get(t)
                lab = e["model_number"] + (" (series)" if e.get("series") else "")
                cells.append(f'<span class="pn">{self.page_link(here, pid, lab) if pid else h(lab)}</span>')
            for k, pid in hits.items():
                if k.startswith("__page__"): cells.append(f'<span>{self.page_link(here, pid)}</span>')
            comp = '<br><span class="muted">accessory/battery only</span>' if r.get("component_only") else ""
            bl = ", ".join(h(brand_name(x)) for x in r.get("brands") or []) or "—"
            trs.append(f'<tr data-q="{h(" ".join(self._ntok(e["model_number"]) for e in r.get("models") or []))}"><td>{h(r["date"])}</td><td>{bl}</td>'
                       f'<td><a href="{h(r["url"])}" rel="noopener">{h(r["title"])}</a>{comp}</td><td>{" ".join(cells) or "<span class=muted>no model numbers in the notice</span>"}</td>'
                       f'<td>“{qfrag(r["hazard"]["quote"])}” {self.source_anchor(r["hazard"]["src"], r["hazard"].get("loc"))}</td></tr>')
        b.append('<div class="table-wrap"><table id="rt"><thead><tr><th>Date</th><th>Brand</th><th>Notice</th><th>Model numbers</th><th>Hazard</th></tr></thead><tbody>' + "".join(trs) + "</tbody></table></div>")
        b.append("""<script>(function(){var q=document.getElementById('rq');if(!q)return;q.addEventListener('input',function(){var v=q.value.toLowerCase().replace(/[^a-z0-9]/g,'');document.querySelectorAll('#rt tbody tr').forEach(function(tr){var d=tr.getAttribute('data-q')||'';tr.style.display=(!v||d.split(' ').some(function(t){return t&&(t.indexOf(v)===0||v.indexOf(t)===0);}))?'':'none';});});})();</script>""")
        if rows:
            b.append('<h2>Recalls recorded from other agencies</h2><p class="muted">Recall notices quoted on model pages from sources other than the CPSC list above.</p>')
            b.append('<div class="table-wrap"><table><thead><tr><th>Brand</th><th>Model</th><th>Recall</th><th>Source</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")
        self.write(here, "Safety recalls", "".join(b), [("index.html", "Home"), (None, "Recalls")],
                   desc="US vacuum and floor-care safety recalls from the CPSC database, with recalled model numbers linked to model pages.")

    def parts_finder_page(self):
        here = "parts.html"
        kinds = {"bag": "Bag", "belt": "Belt", "filter": "Filter"}
        rows = []
        for m in sorted(self.wiki["models"].values(), key=lambda x: (brand_name(x.get("brand")), x.get("name") or "")):
            specs, cons, parts, _ = self._eff(m)
            seen = set()
            for c in cons:
                pn = (c.get("part_number") or {}).get("v") if isinstance(c.get("part_number"), dict) else None
                k = c.get("kind")
                if not pn or (k, pn) in seen: continue
                seen.add((k, pn))
                rows.append((brand_name(m.get("brand")), m, kinds.get(k, words(k or "").capitalize() or "Other"), c.get("name") or "", pn, c.get("part_number")))
            for p in parts:
                pn = (p.get("part_number") or {}).get("v") if isinstance(p.get("part_number"), dict) else None
                cat = p.get("category") or ""
                if not pn or cat not in ("belt", "filter", "bag", "brush_roll", "battery") or (cat, pn) in seen: continue
                seen.add((cat, pn))
                rows.append((brand_name(m.get("brand")), m, {"brush_roll": "Brush roll", "battery": "Battery"}.get(cat, kinds.get(cat, cat)), p.get("name") or "", pn, p.get("part_number")))
        body = []
        for br, m, kind, name, pn, claim in rows:
            body.append(f'<tr data-k="{h(kind.lower())}" data-t="{self.tier(m)}"><td>{h(br)}</td><td>{self.a(here, "model", m["id"])}{(" " + self.tier_badge(m)) if self.tier(m) == "B" else ""}</td><td>{h(kind)}</td><td>{h(name)}</td><td>{self.order_number(claim)}</td></tr>')
        kinds_present = sorted({r[2] for r in rows})
        b = ["<h1>Find a bag, belt or filter</h1>",
             '<p class="lede">Find bags, belts, filters, brush rolls and batteries by model. A store number identifies the item in the maker’s shop. Use the product name to check the listing.</p>',
             '<p>Type a brand, model or part number to narrow the list. A number listed for one model is not a claim that it fits any other model; '
             f'for bag shapes shared across machines see <a href="{h(rel(here, "bags/index.html"))}">Bag types</a>. '
             f'To start from a part number and see every model that takes it, use <a href="{h(rel(here, "consumables/index.html"))}">Bags, belts and filters</a>.</p>',
             '<p class="finder"><label for="pf">Filter </label><input id="pf" type="search" placeholder="e.g. Kenmore, 50688, belt, HEPA" style="width:min(30rem,100%);padding:.5rem .6rem;font:inherit"> '
             '<select id="pk" aria-label="Kind" style="padding:.45rem;font:inherit"><option value="">All kinds</option>' +
             "".join(f'<option value="{h(k.lower())}">{h(k)}</option>' for k in kinds_present) + '</select> '
             '<select id="ptier" aria-label="Tier" style="padding:.45rem;font:inherit"><option value="">Quote-checked and auto-extracted</option><option value="A">Quote-checked only</option><option value="B">Auto-extracted only</option></select> <span id="pc" class="muted"></span></p>',
             f'<div class="table-wrap"><table id="pt"><thead><tr><th>Brand</th><th>Model</th><th>Kind</th><th>Name</th><th>Part or store number (source)</th></tr></thead><tbody>{"".join(body)}</tbody></table></div>',
             """<script>(function(){var q=document.getElementById('pf'),k=document.getElementById('pk'),c=document.getElementById('pc'),rs=[].slice.call(document.querySelectorAll('#pt tbody tr'));
var tr=document.getElementById('ptier');function f(){var t=q.value.toLowerCase().trim(),kk=k.value,tt=tr.value,n=0;rs.forEach(function(r){var ok=(!kk||r.dataset.k===kk)&&(!tt||r.dataset.t===tt)&&(!t||r.textContent.toLowerCase().indexOf(t)>=0);r.style.display=ok?'':'none';if(ok)n++;});c.textContent=n+' of '+rs.length+' rows';}
q.addEventListener('input',f);k.addEventListener('change',f);tr.addEventListener('change',f);var u=new URLSearchParams(location.search).get('q');if(u){q.value=u;}f();})();</script>"""]
        pl_rows = []
        for pl in sorted(self.wiki["part_listings"].values(), key=lambda x: brand_name(x.get("brand"))):
            for it in pl.get("items") or []:
                fits = self.listing_models(here, it)
                q = "; ".join(sorted({f["match"]["quote"] for f in it.get("fits") or []}))
                pn = self.order_number(it["part_number"]) if it.get("part_number") else '<span class="muted">—</span>'
                pl_rows.append(f'<tr><td>{h(brand_name(pl.get("brand")))}</td><td>{self.listing_link(it)}</td><td>{pn}</td><td>{fits}</td>'
                               f'<td><details><summary>quote</summary><q>{h(q)}</q> {self.source_anchor(it["fits"][0]["match"]["src"])}</details></td></tr>')
        if pl_rows:
            nl = sum("model" in fit for pl in self.wiki["part_listings"].values()
                     for it in pl["items"] for fit in it["fits"])
            b.append(f'<h2 id="mfr-listings">Manufacturer store listings</h2>'
                     f'<p><span class="badge tier-b">auto-extracted</span> {len(pl_rows)} part and accessory listings from manufacturers\' own store catalogues, with {nl} links to the model '
                     'numbers or names in their titles and descriptions. A series or variant without an exact match appears as plain text. '
                     'Fit is the manufacturer\'s listing; it was not checked against a manual. The filter box above narrows this table too.</p>'
                     f'<div class="table-wrap"><table id="plt"><thead><tr><th>Brand</th><th>Listing</th><th>Part or store number</th><th>Model compatibility</th><th>Source</th></tr></thead><tbody>{"".join(pl_rows)}</tbody></table></div>'
                     """<script>(function(){var q=document.getElementById('pf'),rs=[].slice.call(document.querySelectorAll('#plt tbody tr'));function f(){var t=q.value.toLowerCase().trim();rs.forEach(function(r){r.style.display=(!t||r.textContent.toLowerCase().indexOf(t)>=0)?'':'none';});}q.addEventListener('input',f);f();})();</script>""")
        self.write(here, "Find a bag, belt or filter", "".join(b), [("index.html", "Home"), (None, "Parts finder")],
                   desc="Bag, belt, filter, brush roll and battery numbers by model, each quoted from the manufacturer.")

    def default_compare_pair(self):
        """The two models compare.html opens on: full, quote-checked pages of the same type from different brands, the pair
        with the most specs in common, then the most specs in total, then the lowest ids. None if no pair qualifies."""
        pools = collections.defaultdict(list)
        for mid in sorted(self.wiki["models"]):
            m = self.wiki["models"][mid]
            if m.get("status") == "full" and self.tier(m) == "A" and m.get("type"):
                pools[m["type"]].append((mid, m.get("brand"), {k for k, v in (self._eff(m)[0] or {}).items() if v}))
        ranked = [(-len(sa & sb), -len(sa) - len(sb), a, b) for ms in pools.values()
                  for (a, ba, sa), (b, bb, sb) in itertools.combinations(ms, 2) if ba != bb and sa & sb]
        return min(ranked)[2:] if ranked else None

    def compare_page(self):
        here = "compare.html"
        data = {}
        for m in sorted(self.wiki["models"].values(), key=lambda x: (brand_name(x.get("brand")), x.get("name") or "")):
            specs, cons, parts, issues = self._eff(m)
            sp = {}
            for k, v in (specs or {}).items():
                if isinstance(v, dict) and v.get("v") not in (None, ""):
                    vv, uu = features.claim_text(v.get("v")), str(v.get("unit") or "")
                    sp[spec_label(k)] = (vv if (not uu or vv.strip().lower().endswith(uu.strip().lower())) else vv + " " + uu, "doubtful" if features.is_doubtful(v) else "" if v.get("method") or v.get("conf") == "high" else (v.get("conf") or ""))
            pns = []
            for c in cons:
                number = c.get("part_number")
                if isinstance(number, dict) and number.get("v"):
                    label = words(c.get("kind") or "")
                    if features.store_number(number):
                        label = f'{c["name"]} · store number'
                    pns.append(f'{label}: {number["v"]}')
            data[m["id"]] = {"n": m.get("name"), "b": brand_name(m.get("brand")), "t": type_label(m.get("type")) if m.get("type") else "", "s": m.get("status"),
                             "u": page_path("model", m["id"]), "sp": sp, "pn": pns[:8], "iss": len(issues), "tr": self.tier(m)}
            if m.get("region"):
                data[m["id"]]["region"] = m["region"]
        import json as _j
        first = self.default_compare_pair() or (list(data) + list(data)[-1:])[:2]
        opts = "".join(f'<option value="{h(i)}">{h(d["b"])} · {h(d["n"])}{" (auto-extracted)" if d["tr"] == "B" else ""}</option>' for i, d in data.items())
        b = ["<h1>Compare two machines</h1>",
             '<p class="lede">Pick two models to compare their specs. A dash means this wiki page has no value recorded for that field.</p>',
             '<p class="muted">Brands measure differently (for example amps vs. watts, or air watts by different methods), so numbers in the same row are not always comparable. '
             f'See the <a href="{h(rel(here, "about.html#glossary"))}">glossary</a> for what each spec means.</p>',
             f'<p class="cmp-pick"><label>First <select id="ca">{opts}</select></label> <label>Second <select id="cb">{opts}</select></label></p>',
             '<div id="cmp" class="table-wrap"></div>',
             features.data_script(self, "compare-data.js", "CMP", data),
             f"<script>var CMP_FIRST={_j.dumps(list(first))};</script>",
             """<script>(function(){var a=document.getElementById('ca'),b=document.getElementById('cb'),o=document.getElementById('cmp'),P=new URLSearchParams(location.search),D=CMP_FIRST;
function g(k){var v=P.get(k);return v&&CMP[v]?v:'';}var pa=g('a'),pb=g('b');
a.value=pa||(pb===D[0]?D[1]:D[0]);b.value=pb||(a.value===D[1]?D[0]:D[1]);
function e(s){return String(s).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function r(){var x=CMP[a.value],y=CMP[b.value];if(!x||!y)return;var ks=[];[x,y].forEach(function(d){Object.keys(d.sp).forEach(function(k){if(ks.indexOf(k)<0)ks.push(k);});});
function c(d,k){var v=d.sp[k];return v?e(v[0])+(v[1]?' <span class="conf conf-'+e(v[1])+'">'+e(v[1])+'</span>':''):'<span class="muted">—</span>';}
function nm(d){return d.n.toLowerCase().indexOf(d.b.toLowerCase())===0?d.n:d.b+' '+d.n;}var la=' data-label="'+e(nm(x))+'"',lb=' data-label="'+e(nm(y))+'"';
var h='<'+'table data-stack><'+'thead><tr><th>Spec</th><th><a href="'+e(x.u)+'">'+e(nm(x))+'</a></th><th><a href="'+e(y.u)+'">'+e(nm(y))+'</a></th></tr></thead><tbody>';
function row(k,p,q){return '<tr><th>'+k+'</th><td'+la+'>'+p+'</td><td'+lb+'>'+q+'</td></tr>';}
function tl(d){return d.tr==='B'?'<span class="badge tier-b">auto-extracted</span>':'quote-checked';}
var dash='<span class="muted">—</span>';
h+=row('Type',e(x.t),e(y.t));
if(x.region||y.region)h+=row('Region',x.region?e(x.region):dash,y.region?e(y.region):dash);
h+=row('Page status',e(x.s),e(y.s))+row('Tier',tl(x),tl(y));
ks.forEach(function(k){h+=row(e(k),c(x,k),c(y,k));});
h+=row('Bag / belt / filter numbers',e(x.pn.join(', '))||dash,e(y.pn.join(', '))||dash);
h+=row('Troubleshooting topics',x.iss,y.iss)+'</tbody></'+'table>';
if(!ks.length)h+='<p class="muted">Neither page has sourced specs yet.</p>';
h+='<p class="muted">Open each model page for the source and quote behind every value.</p>';o.innerHTML=h;
history.replaceState(null,'','?a='+encodeURIComponent(a.value)+'&b='+encodeURIComponent(b.value));}
a.addEventListener('change',r);b.addEventListener('change',r);r();})();</script>"""]
        self.write(here, "Compare two machines", "".join(b), [("index.html", "Home"), (None, "Compare")],
                   desc="Compare the sourced specs of two vacuum wiki model pages side by side.")

    def about_page(self):
        here = "about.html"
        gl = [
            ("Full / partial / stub", "How complete a model page is. " + " ".join(STATUS_INFO.values())),
            ("Confidence (high / medium / low)", "High (the default, not labelled on pages): the manufacturer states the value for this model. Medium: stated for a family or series, or an encyclopedia pointer, or our classification. Low: weak or indirect evidence. Values auto-extracted from product pages carry an auto label instead of a confidence."),
            ("Quote", "The exact text from the source that supports a value, found in the cached document by the validator."),
            ("Family", "A group of models that share a manual or a model-number series. Family pages list the models; values shown there apply to all of them unless the model page says otherwise."),
            ("Source wording / our classification", "For cleaning methods: 'source wording' means the source itself uses the term; 'our classification' means the source describes the process in other words and the wiki put it in a category."),
            ("Water-rinse extraction", "Spraying water or solution into carpet and vacuuming it back out. Often sold as 'steam cleaning' or 'hot water extraction'; the wiki records 'heated water' only when a source says the machine heats it."),
            ("Encapsulation", "Low-moisture carpet cleaning where a polymer chemical surrounds soil, dries, and is vacuumed away."),
            ("Dry compound", "A damp absorbent powder brushed into carpet with a machine, then vacuumed up."),
            ("Power nozzle / power head", "A floor tool with its own motor-driven brush, usually on a canister or central vacuum."),
            ("HEPA", "High-efficiency particulate air filter. The wiki records HEPA only where the manufacturer uses the term."),
            ("Water lift / sealed suction", "How high the motor can lift a column of water, a common suction figure for central and shop vacs."),
            ("Air watts", "A combined airflow and suction rating stated by some manufacturers. Not comparable across brands unless the method is the same."),
            ("Licensee", "A company that makes or sells products under another company's brand (for example Kenmore products made under licence)."),
            ("Encyclopedia pointer", "A secondary source (such as an encyclopedia article) used only to point at history facts. Never high confidence."),
            ("Seller-claimed", "A value from a marketplace listing, not the manufacturer. Kept separate and never counted as verified."),
        ]
        gl_specs = [
            ("Motor power (W)", "motor_power_w", "Electrical input power of the motor in watts, as printed on the rating plate or spec sheet. It measures power drawn, not cleaning performance."),
            ("Motor current (A)", "motor_current_a", "Current drawn in amps. US manufacturers often rate uprights in amps instead of watts; at 120 V, 1 A is roughly 120 W of input."),
            ("Airflow (CFM / l/s)", "airflow_cfm", "Volume of air the machine moves, in cubic feet per minute or litres per second. Higher airflow carries debris better; measurement methods vary by maker."),
            ("Water lift / sealed pressure", "water_lift_in", "Maximum suction with the inlet sealed, in inches of water (or kPa / mbar). Important for long hoses and central systems."),
            ("Air watts", "air_watts", "A figure combining airflow and suction. Only meaningful when compared using the same test method."),
            ("Cleaning width / cleaning path", "cleaning_width_in", "Width of the strip the floor head cleans in one pass."),
            ("Cord length / operating radius", "cord_length_ft", "Cord length is the power cord alone. Operating radius (reach) is cord plus hose and wand, measured from the outlet."),
            ("Bag / bin / dust cup capacity", "bag_capacity", "How much the bag, bin or cup holds, as stated by the maker (in litres, quarts or 'dry' volume). Usable capacity is often less."),
            ("Filtration", "filtration", "The filter type or filtration claim the manufacturer prints, for example HEPA or a filter class. Recorded in the maker's words."),
            ("Runtime / charge time", "runtime_min", "Battery runtime on the stated power setting, and time to recharge. Runtime usually falls sharply on boost or max modes."),
            ("Sound level (dB(A))", "sound_dba", "Noise in A-weighted decibels as declared by the maker. Each 10 dB is roughly twice as loud to the ear."),
            ("Brush speed (rpm)", "brush_rpm", "Revolutions per minute of the brush roll or pad driver."),
            ("Solution / recovery tank", "solution_tank", "On carpet cleaners and scrubbers: the clean-water tank and the dirty-water tank."),
            ("Dust class (L / M / H)", "dust_class", "EN 60335-2-69 classes for hazardous dust: L (low), M (medium), H (high risk). Shown only when the manufacturer states it."),
            ("Mapping / navigation", "mapping", "How a robot locates itself (for example LiDAR or camera-based), in the maker's wording."),
        ]
        b = ["<h1>About this wiki</h1>",
             '<p class="lede">This is a sourced vacuum reference with open code and data. It carries no ads, analytics or affiliate links.</p>',
             "<h2>How pages are made</h2><ol>",
             "<li>Manufacturer manuals, spec sheets and product pages are downloaded and kept as local reference copies (not republished).</li>",
             "<li>Each spec, part number, date or relation is written as a claim: a value, the source, the page, a verbatim quote and a confidence.</li>",
             "<li>A validator looks for every quote in the source text and for the value in the quote. Some older quotes still fail, and a quote does not always spell out the value, most often for the machine type.</li>",
             "<li>Spec values, part numbers and dates are never estimated. A value the source does not print is left empty and listed under <em>Open gaps</em>.</li>",
             "<li>Troubleshooting and maintenance entries cite the source for each summary. Some maintenance cards point directly to a section of the manual.</li>",
             "<li>Some text is editorial and is not a sourced claim: brand and family summaries, the glossary, and how pages are grouped into families and categories. Links from a machine to a technology are found by keyword matching in the machine's own manual and are labelled as automatic.</li></ol>",
             "<h2>What is not covered</h2>",
             "<p>Air purifiers, pressure washers and other non-floor-care products in a brand's range are left out on purpose. Brands whose documents could not be fetched are listed as gaps rather than written from memory. History pages use some encyclopedia pointers; those are labelled and capped at medium confidence.</p>",
             '<h2 id="glossary">Glossary</h2><dl class="glossary">']
        for term, d in gl:
            b.append(f"<dt>{h(term)}</dt><dd>{h(d)}</dd>")
        b.append('</dl><h3 id="spec-terms">Spec terms</h3><dl class="glossary">')
        for term, key, d in gl_specs:
            b.append(f'<dt id="g-{h(key)}">{h(term)}</dt><dd>{h(d)}</dd>')
        b.append("</dl><p class=\"muted\">Glossary definitions are editorial explanations, not sourced claims.</p>")
        kc = collections.Counter(self.tier(m) for m in self.wiki["models"].values())
        b.append('<h2 id="tiers">Tiers: how much checking a page has had</h2><dl class="glossary">'
                 f'<dt>Quote-checked ({kc.get("A", 0)} pages)</dt><dd>{h(self.TIER_INFO["A"])} These pages can include troubleshooting, maintenance and family links.</dd>'
                 f'<dt>Auto-extracted ({kc.get("B", 0)} pages)</dt><dd>{h(self.TIER_INFO["B"])} Each value records the page URL, the date it was fetched and how it was read '
                 '(the page\'s structured data, its spec table, its data layer or the store\'s product feed). The validator checks that every value has that provenance and that the page is on the manufacturer\'s own site; '
                 'it does not check the value against a manual. A sample of about 5% per brand is re-checked against the live page; a brand whose error rate is over 2% is moved down to known-model-number only.</dd>'
                 f'<dt>Known model numbers ({len(self.wiki["known"])})</dt><dd>{h(self.TIER_INFO["C"])} They live on <a href="{h(rel(here, "known/index.html"))}" rel="nofollow">the known model numbers list</a>, which is never indexed and is left out of browse pages and the sitemap.</dd></dl>')
        self.write(here, "About and glossary", "".join(b), [("index.html", "Home"), (None, "About")])

    def not_found_page(self):
        # served by most static hosts for missing paths; links are root-relative because the URL is unknown
        body = features.not_found_body()
        html_s = self.shell("404.html", "Page not found", body, desc="Page not found.")
        html_s = html_s.replace('href="style.css"', 'href="/style.css"')
        html_s = re.sub(r'href="(?![a-z]+:|/|#)([^"]+)"', r'href="/\1"', html_s)
        html_s = html_s.replace('action="search.html"', 'action="/search.html"')
        html_s = features.finalize_html(self, "404.html", html_s, notfound=True)
        (self.out / "404.html").write_text(html_s, encoding="utf-8")

    def random_page(self):
        here = "random.html"
        body = ('<h1>Random page</h1><p id="rnd">Opening a random model page. If nothing happens, choose one from <a href="all.html">All pages</a>.</p>'
                '<script src="search-index.js"></script>'
                "<script>(function(){var x=(window.SEARCH_INDEX||[]).filter(function(i){return i.kind==='model'&&!i.nf;});"
                "if(x.length){location.replace(x[Math.floor(Math.random()*x.length)].href);}})();</script>")
        self.write(here, "Random page", body, [("index.html", "Home"), (None, "Random page")], desc="Opens a random model page.")

    def all_pages(self):
        here = "all.html"
        groups = collections.defaultdict(list)
        for path, title in self.written:
            top = path.split("/")[0] if "/" in path else "general"
            groups[top].append((path, title))
        names = {"general": "General", "models": "Model pages", "families": "Families", "brands": "Brands", "categories": "Machine types",
                 "manufacturers": "Companies", "history": "History events", "tech": "Technologies", "chemicals": "Chemicals", "bags": "Bag types", "clusters": "Clusters"}
        b = ["<h1>All pages</h1>", f'<p class="lede">Every page in this build ({len(self.written)} pages), for browsing and link checking.</p>']
        names.update(dict(features.ALL_GROUPS))
        for g in ["general", "brands", "categories", "families", "models", "manufacturers", "history", "tech", "chemicals", "bags", "clusters"] + [d for d, _ in features.ALL_GROUPS]:
            if not groups.get(g):
                continue
            b.append(f"<h2>{h(names[g])} ({len(groups[g])})</h2><ul class=\"cols\">")
            for path, title in sorted(groups[g], key=lambda x: x[1].lower()):
                b.append(f'<li><a href="{h(rel(here, path))}">{h(title)}</a></li>')
            b.append("</ul>")
        self.write(here, "All pages", "".join(b), [("index.html", "Home"), (None, "All pages")])

    def index_list(self, here, title, items, crumbs):
        body = [f"<h1>{h(title)}</h1>", '<ul class="index">']
        body.extend(f"<li>{link}</li>" for link in items)
        body.append("</ul>")
        self.write(here, title, "".join(body), crumbs)

    def vintage_section(self, here):
        """Models made before 2000, listed only when a cited source dates the model itself (model.years)."""
        rows = []
        for m in self.wiki["models"].values():
            if m.get("tier") == "C" or not m.get("years"):
                continue
            mt = re.match(r"\s*(\d{4})", str(m["years"].get("v") or ""))
            if mt and int(mt.group(1)) < 2000:
                rows.append((int(mt.group(1)), m.get("name") or m["id"], m))
        if not rows:
            return ""
        rows.sort(key=lambda r: (r[0], r[1]))
        b = ['<h2 id="vintage">Vintage machines</h2>',
             '<p>Models on this wiki that were introduced before 2000. A model is listed only when a cited source dates the model itself; '
             'each date links to its footnote on the model page. Many of these pages are short because the original manuals survive only as scans.</p>']
        dec = None
        for y, _, m in rows:
            d = y // 10 * 10
            if d != dec:
                if dec is not None:
                    b.append("</ul>")
                b.append(f"<h3>{d}s</h3><ul>")
                dec = d
            b.append(f'<li>{self.a(here, "model", m["id"])} <span class="muted">({h(str(m["years"].get("v")))})</span></li>')
        b.append("</ul>")
        return "".join(b)

    def history_hub(self):
        here = "history.html"
        tl = self.wiki["timeline"] or {"title": "History of the vacuum cleaner", "eras": [], "tech_chains": [], "counts": {}}
        b = [f'<h1>{h(tl.get("title") or "History")}</h1>']
        b.append('<p class="lede">Patents, products and company events from the carpet sweeper to robot vacuums. Each event page quotes its source for the date. '
                 '<span class="badge approximate">approximate</span> means the source gives only a decade or a range; '
                 '<span class="badge disputed">disputed</span> means sources disagree and both dates are shown, with none chosen. '
                 'Some company-history facts rest on encyclopedia pointers; those are labelled on the event page.</p>')
        eras = tl.get("eras") or []
        b.append('<nav class="toc" aria-label="Eras">' + " ".join(f'<a href="#era-{i}">{h(era.get("label"))}</a>' for i, era in enumerate(eras))
                 + ' <a href="#vintage">Vintage machines</a></nav>')
        b.append('<div class="timeline">')
        for i, era in enumerate(eras):
            b.append(f'<h2 id="era-{i}">{h(era.get("label"))}</h2>')
            for eid in era.get("events") or []:
                e = self.wiki["events"].get(eid)
                if not e:
                    continue
                d = e.get("date") or {}
                when = d.get("start") or ""
                if d.get("end"):
                    when += f"–{d['end']}"
                st = e.get("date_status")
                badge = f' <span class="badge {h(st)}">{h(st)}</span>' if st and st != "confirmed" else ""
                b.append(
                    f'<article><div class="when">{h(when)}</div>'
                    f'<h3>{self.a(here, "history_event", eid)}</h3>{badge}'
                    f'<p>{h(e.get("description") or "")}</p></article>'
                )
        b.append("</div>")
        b.append(self.vintage_section(here))
        chains = tl.get("tech_chains") or []
        if chains:
            b.append("<h2>Technology chains</h2><p class=\"muted\">An editorial grouping of related technologies in date order, not a sourced claim that one was derived from the other.</p><ul>")
            for chain in chains:
                parts = [self.a(here, "tech_milestone", tid) for tid in chain]
                b.append("<li>" + " → ".join(parts) + "</li>")
            b.append("</ul>")
        b.append("<h2>Manufacturers</h2><ul>")
        for m in sorted(self.wiki["manufacturers"].values(), key=lambda x: x.get("name") or ""):
            founded = (m.get("founded") or {}).get("v", "unknown")
            b.append(f'<li>{self.a(here, "manufacturer", m["id"])} — founded {h(founded)}</li>')
        b.append("</ul>")
        self.write(here, tl.get("title") or "History", "".join(b), [("index.html", "Home"), (None, "History")])

    def fittings_page(self):
        here = "fittings.html"
        chart = self.wiki["chart"] or {"fittings": [], "relations": []}
        b = [
            "<h1>Fitting chart</h1>",
            '<p class="lede">Hose, wand and tool ends. Nominal sizes are OEM-stated when a quote exists. Caliper measurements are empty until someone measures a genuine part. Cross-brand fit is unverified unless an OEM document says otherwise.</p>',
            f'<p>See the <a href="{h(rel(here, "adapters.html"))}">adapter compatibility matrix</a> for which ends fit each other, with unknowns marked.</p>',
            "<h2>Fittings</h2>",
        ]
        rows = []
        for f in chart.get("fittings") or []:
            meas = f.get("measured") or {}
            meas_s = ", ".join(
                f"{h(k)}={h(v)}" for k, v in meas.items() if v is not None
            ) or "unmeasured"
            used = ", ".join(self.a(here, "family", u) if u in self.wiki["families"] else self.a(here, "model", u) for u in f.get("used_by") or [])
            rows.append(
                f'<tr id="{h(f.get("id"))}">'
                f"<td>{h(f.get('name'))}</td>"
                f"<td>{h(f.get('system'))}</td>"
                f"<td>{h(f.get('gender') or '')}</td>"
                f"<td>{self.claim(f.get('nominal'), empty='')}</td>"
                f"<td>{meas_s}</td>"
                f"<td><span class=\"badge {h(f.get('status'))}\">{h(f.get('status'))}</span></td>"
                f"<td>{used}</td>"
                f"<td>{h(f.get('notes') or '')}{self.ref_list(f.get('refs'))}</td>"
                "</tr>"
            )
        b.append('<div class="table-wrap"><table><thead><tr><th>Fitting</th><th>System</th><th>Gender</th><th>Nominal</th><th>Measured</th><th>Status</th><th>Used by</th><th>Notes</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")
        b.append("<h2>Relations</h2>")
        rel_rows = []
        for r in chart.get("relations") or []:
            reln = r.get("relation")
            if reln is False:
                reln = "no"
            rel_rows.append(
                "<tr>"
                f"<td>{self.a(here, 'fitting', r.get('a'))}</td>"
                f"<td>{h(reln)}</td>"
                f"<td>{self.a(here, 'fitting', r.get('b'))}</td>"
                f"<td><span class=\"badge {h(r.get('basis'))}\">{h(r.get('basis'))}</span></td>"
                f"<td>{h(r.get('adapter') or '')}</td>"
                f"<td>{h(r.get('notes') or '')}{self.ref_list(r.get('refs'))}</td>"
                "</tr>"
            )
        b.append('<div class="table-wrap"><table><thead><tr><th>A</th><th>Relation</th><th>B</th><th>Basis</th><th>Adapter</th><th>Notes</th></tr></thead><tbody>' + "".join(rel_rows) + "</tbody></table></div>")
        self.write(here, "Fitting chart", "".join(b), [("index.html", "Home"), (None, "Fittings")])

    def unverified_page(self):
        here = "unverified.html"
        seller = []
        pointers = []
        for rel_path, d in self.wiki["docs"]:
            kind = d.get("kind")
            ident = d.get("id")
            for npath, node, nk in walk_nodes(d):
                src = (self.wiki["sources"].get(node.get("src")) or {})
                st = src.get("source_type")
                if is_listed(node) or node.get("display_label") == "seller-claimed" or st == "seller_listing_unverified":
                    seller.append((kind, ident, npath, node, st))
                elif st == "encyclopedia_pointer":
                    pointers.append((kind, ident, npath, node, st))
        unverified_rel = [
            r for r in (self.wiki["chart"] or {}).get("relations") or []
            if r.get("basis") == "unverified"
        ]
        clusters = list(self.wiki["clusters"].values())

        b = [
            "<h1>Unverified and seller-claimed values</h1>",
            '<div class="callout"><p><strong>Seller-claimed</strong> means a marketplace listing stated the value. It is not an OEM document and is not treated as verified. Manufacturer model pages in this wiki do not carry seller-claimed specs.</p>',
            "<p>Unverified fitting relations mean no OEM document and no measurement established the fit.</p></div>",
        ]
        if clusters:
            b.append("<h2>Spec clusters</h2><ul>")
            for c in clusters:
                b.append(f'<li>{self.a(here, "spec_cluster", c["id"])} <span class="badge unverified">accuracy: unverified</span></li>')
            b.append("</ul>")
        else:
            b.append('<p>No <code>spec_cluster</code> pages are present in the current data.</p>')

        b.append(f"<h2>Seller-claimed values ({len(seller)})</h2>")
        if not seller:
            b.append("<p>None. The validator also reports 0 seller-claimed values on manufacturer pages.</p>")
        else:
            b.append('<div class="table-wrap"><table><thead><tr><th>Page</th><th>Field</th><th>Value</th></tr></thead><tbody>')
            for kind, ident, npath, node, st in seller:
                link = self.a(here, kind, ident) if ident else h(kind)
                b.append(f"<tr><td>{link}</td><td>{h(npath)}</td><td>{self.claim(node)}</td></tr>")
            b.append("</tbody></table></div>")

        b.append(f"<h2>Unverified fitting relations ({len(unverified_rel)})</h2>")
        if unverified_rel:
            b.append('<p>These are <strong>not</strong> seller listings. They are chart rows whose fit has not been measured or stated by an OEM.</p>')
            b.append("<ul>")
            for r in unverified_rel:
                reln = r.get("relation")
                if reln is False:
                    reln = "no"
                b.append(f'<li>{self.a(here, "fitting", r.get("a"))} — {h(reln)} — {self.a(here, "fitting", r.get("b"))} ({h(r.get("notes") or "")})</li>')
            b.append("</ul>")
            b.append(f'<p><a href="{h(rel(here, "fittings.html"))}">Full fitting chart</a></p>')

        b.append(f"<h2>Encyclopedia-pointer claims ({len(pointers)})</h2>")
        b.append('<p class="muted">Secondary pointers (not OEM). Confidence is capped at medium by the history checker. Listed so they are not mistaken for manufacturer quotes.</p>')
        if pointers:
            b.append('<div class="table-wrap"><table><thead><tr><th>Page</th><th>Field</th><th>Value</th></tr></thead><tbody>')
            for kind, ident, npath, node, st in pointers[:200]:
                link = self.a(here, kind, ident) if ident else h(kind)
                b.append(f"<tr><td>{link}</td><td>{h(npath)}</td><td>{self.claim(node)}</td></tr>")
            b.append("</tbody></table></div>")
            if len(pointers) > 200:
                b.append(f'<p class="muted">Showing 200 of {len(pointers)}.</p>')
        self.write(here, "Unverified / seller-claimed", "".join(b), [("index.html", "Home"), (None, "Unverified")])

    def search_page(self):
        here = "search.html"
        body = """
<h1>Search</h1>
<p class="lede">Searches page names, brands, model numbers and part numbers in this browser; queries are not sent to a server. Punctuation in numbers is ignored (116.20112, 116-20112 and 11620112 are equivalent) and minor misspellings are matched. Machines without a known number can be narrowed down with <a href="find.html">Identify a machine</a>.</p>
<p id="search-status" class="muted" role="status" aria-live="polite"></p>
<p class="search-big"><input id="q" type="search" aria-label="Search the wiki" placeholder="SEBO FELIX, GN, 7029AM, HEPA…"></p>
<p class="muted">See also: <a href="parts.html">Parts finder</a> (bag, belt and filter numbers by model) · <a href="compare.html">Compare</a> (two machines side by side).</p>
<ul id="results"></ul>
<script src="search-index.js"></script>
<script src="search.js"></script>
"""
        self.write(here, "Search", body, [("index.html", "Home"), (None, "Search")])

    def tier_counts_html(self, here):
        ms = list(self.wiki["models"].values())
        c = collections.Counter(self.tier(m) for m in ms)
        byb = collections.defaultdict(collections.Counter)
        for m in ms: byb[m.get("brand")][self.tier(m)] += 1
        for k in self.wiki["known"].values(): byb[k.get("brand")]["C"] += 1
        rows = "".join(f'<tr><td>{h(brand_name(br))}</td><td>{n.get("A", 0)}</td><td>{n.get("B", 0)}</td><td>{n.get("C", 0)}</td></tr>'
                       for br, n in sorted(byb.items(), key=lambda kv: (-(kv[1].get("B", 0) + kv[1].get("A", 0)), brand_name(kv[0]))) if n.get("B") or n.get("C"))
        out = (f'<section class="card tiers"><h2>Verification</h2><p><strong>{c.get("A", 0)}</strong> quote-checked · '
               f'<strong>{c.get("B", 0)}</strong> auto-extracted from manufacturer product pages (not checked against a manual) · '
               f'<a href="{h(rel(here, "known/index.html"))}" rel="nofollow"><strong>{len(self.wiki["known"])}</strong> known model numbers</a> (no details). '
               f'<a href="{h(rel(here, "about.html#tiers"))}">What the tiers mean</a>.</p>')
        if rows:
            out += ('<details><summary>Per brand</summary><div class="table-wrap"><table><thead><tr><th>Brand</th><th>Quote-checked</th><th>Auto-extracted</th><th>Known numbers</th></tr></thead><tbody>'
                    + rows + "</tbody></table></div><p class=\"muted\">Brands with only quote-checked pages are not listed here.</p></details>")
        return out + "</section>"

    def known_pages(self):
        """Tier C: one noindex list per brand plus an index. Not linked from browse pages' model lists, not in the sitemap."""
        byb = collections.defaultdict(list)
        for k in self.wiki["known"].values(): byb[k.get("brand")].append(k)
        here = "known/index.html"
        b = ["<h1>Known model numbers</h1>",
             '<p class="lede">Model numbers we know exist, each with the page that lists it, but with no details yet. '
             'They are not checked against a manual and are left out of brand and type lists, the sitemap and search engines.</p>']
        if not byb:
            b.append('<p class="muted">None recorded yet.</p>')
        if byb: b.append("<ul>" + "".join(f'<li><a href="{h(br)}.html" rel="nofollow">{h(brand_name(br))}</a> <span class="count">{len(v)}</span></li>' for br, v in sorted(byb.items())) + "</ul>")
        self.write(here, "Known model numbers", "".join(b), [("index.html", "Home"), (None, "Known model numbers")])
        for br, ks in sorted(byb.items()):
            here = f"known/{br}.html"
            rows = []
            for k in sorted(ks, key=lambda x: str((x.get("model_number") or {}).get("v"))):
                mn = k.get("model_number") or {}
                rows.append(f'<tr id="{h(k["id"])}"><td class="pn">{h(mn.get("v"))}</td><td>{h(k.get("name"))}</td><td>{('<span class="muted">' + UNKNOWN_LABEL + '</span>') if k.get("type") == UNKNOWN_TYPE else h(type_singular(k.get("type")) if k.get("type") else "")}</td><td>{self.source_anchor(mn.get("src"), mn.get("loc"))}</td><td>{" ".join(f'<a href="{h(rel(here, "recalls.html"))}" class="recall-tag">recall {h(r["recall_number"])}</a>' for r, _, _ in self.recalls_for.get(k["id"], []))}</td></tr>')
            body = [f"<h1>{h(brand_name(br))}: known model numbers</h1>",
                    '<div class="callout quiet"><strong>Model numbers only.</strong> Each row records that a model number exists and where it is listed. '
                    'These entries carry no specifications and are not indexed by search engines.</div>',
                    (f'<p class="lede">{len(ks)} model numbers with the source that lists them. No specs or parts here; see <a href="{h(rel(here, page_path("brand", br)))}">{h(brand_name(br))}</a> for pages with details.</p>' if br in self.wiki["brands"] else f'<p class="lede">{len(ks)} model numbers with the source that lists them. No specs or parts here, and no {h(brand_name(br))} pages with details yet.</p>'),
                    '<div class="table-wrap"><table><thead><tr><th>Model number</th><th>Name as listed</th><th>Type</th><th>Source</th><th>Recall</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>"]
            self.write(here, f"{brand_name(br)} known model numbers", "".join(body), [("index.html", "Home"), ("known/index.html", "Known model numbers"), (None, brand_name(br))])

    def draft_pages(self):
        """/legal, /takedown, /bot: draft pages. The sidebar and footer link
        to them; they stay noindex and out of all.html, search and the sitemap.
        Contact goes through the project's GitHub issues."""
        ISSUES = "<a href='https://github.com/drewdrew12345/open-vacuum-wiki/issues'>open an issue on GitHub</a>"
        note = ('<div class="callout draft"><strong>Draft, not final.</strong> Not legal advice.</div>')
        legal = [f"<h1>Legal notes</h1>", note,
            "<h2 id='independent'>Independent site</h2><p>This wiki is independent. It is not affiliated with, sponsored or endorsed by any manufacturer, retailer or parts seller. "
            "Brand names, model names and trademarks belong to their owners and are used in plain text only to identify products. We do not use manufacturers' logos.</p>",
            "<h2 id='facts'>Facts and sources</h2><p>Specifications, model numbers, part numbers, dates and recall facts are facts. They are free to cite; please link the page you used. "
            "Every value names its source. Values on model pages nearly always come from a manufacturer's document or product page (labelled <em>auto-extracted, not checked against a manual</em> where a script read it). "
            "Many known model numbers come from retailers and manual libraries, and a few facts come from government records or Wikipedia. "
            "Short quotes appear only as evidence for a value and are kept to 40 words or so. We link to manufacturers' manuals and to archived copies; we do not republish manuals.</p>",
            "<h2 id='licence'>Content licence</h2><p>The wiki's own text, tables, drawings and data are licensed under Creative Commons Attribution 4.0 (CC BY 4.0), "
            "and its code under the MIT licence, except where a page says otherwise. Neither licence covers quotes. They belong to whoever wrote the source: makers, retailers, manual libraries, Wikipedia's authors and others.</p>",
            "<h2 id='photos'>Photos</h2><p>Each photo shows its author, source and licence under the picture. We use only our own photos, public-domain or Creative Commons files "
            "(CC0, CC BY, CC BY-SA; never NC or ND licences) and press images with a recorded permission. Photos under CC BY-SA keep that licence; our use does not change it.</p>",
            "<h2 id='no-warranty'>No warranty</h2><p>Information is provided as is. Check the manufacturer's manual and the model plate before buying parts, "
            "and follow the manufacturer's safety instructions. Fit and compatibility notes are not a guarantee unless a page shows a measured test. "
            "Recall information comes from the U.S. Consumer Product Safety Commission and other agencies; always check the official notice.</p>",
            "<h2 id='affiliate'>Advertising and affiliate links</h2><p>There are no ads, analytics or affiliate links.</p>",
            "<h2 id='privacy'>Privacy</h2><p>No analytics, cookies or trackers are used by this build. A hosting provider may keep access logs.</p>",
            f"<h2 id='contact'>Contact and corrections</h2><p>Report an error, a rights problem or a takedown request: {ISSUES}. "
            "See <a href='takedown.html'>takedown requests</a>.</p>"]
        self.write("legal.html", "Legal notes (draft)", "".join(legal), [("index.html", "Home"), (None, "Legal (draft)")], desc="Draft legal notes for the vacuum wiki.", draft=True)
        td = ["<h1>Takedown and rights requests</h1>", note,
            "<p>If you believe something on this site uses your copyrighted work, trademark or data without permission, tell us and we will look at it promptly. "
            "We usually remove or replace the material first and discuss afterwards.</p>",
            "<h2 id='how'>How to send a notice</h2>"
            f"<p>To send it, {ISSUES}. Issues are public, so leave out private contact details and ask for another way to send them.</p>",
            "<p>A copyright notice under 17 U.S.C. §512(c)(3) should include:</p><ol>"
            "<li>your physical or electronic signature, or that of the person authorised to act for the owner;</li>"
            "<li>the work you believe is infringed (or a representative list, if there are several);</li>"
            "<li>the exact page and item on this site (the page link and, for a photo, the photo's caption);</li>"
            "<li>your contact details: address, phone and email;</li>"
            "<li>a statement that you believe in good faith that the use is not authorised by the owner, its agent or the law;</li>"
            "<li>a statement that the notice is accurate and, under penalty of perjury, that you are the owner or authorised to act for the owner.</li></ol>",
            "<h2 id='counter'>Counter-notice</h2><p>If we removed something you supplied and you believe that was a mistake, you can send a counter-notice with the details listed in 17 U.S.C. §512(g)(3).</p>",
            "<h2 id='other'>Other requests</h2><p>Trademark concerns, factual corrections, and requests to stop crawling a website (see <a href='bot.html'>our crawler</a>) go to the same address. "
            "A request to stop crawling is honoured permanently.</p>"]
        self.write("takedown.html", "Takedown requests (draft)", "".join(td), [("index.html", "Home"), (None, "Takedown (draft)")], desc="Draft takedown and rights-request page.", draft=True)
        import yaml as _y
        try:
            opt = (_y.safe_load(open(ROOT / "tools" / "crawl_optout.yaml")) or {}).get("hosts") or []
        except FileNotFoundError:
            opt = []
        opt_html = ("<ul>" + "".join(f"<li><code>{h(e.get('host'))}</code> since {h(e.get('requested'))}</li>" for e in opt) + "</ul>") if opt else "<p class='muted'>No opt-out requests so far.</p>"
        n_archived = sum("web.archive.org/" in str((s or {}).get("url")) for s in self.wiki["sources"].values())
        bot = ["<h1>VacuumWikiBot, our crawler</h1>", note,
            "<p>VacuumWikiBot reads public manufacturer product pages and manuals to record facts about vacuum cleaners: model numbers, specifications and part numbers. "
            "It identifies itself as:</p><p><code>VacuumWikiBot/0.1 (+https://github.com/drewdrew12345/open-vacuum-wiki; research crawler; facts only)</code></p>"
            "<p>The code is public, so a request with this name can also come from someone else's copy.</p>",
            "<h2 id='rules'>How it behaves</h2><ul>"
            "<li>It obeys <code>robots.txt</code>, including <code>Crawl-delay</code>; the user-agent token is <code>vacuumwikibot</code>.</li>"
            "<li>It waits at least 3 seconds between requests to a host, and slows down further on errors.</li>"
            "<li>It never logs in, never accepts terms or cookie walls, and never tries to get past a CAPTCHA or bot check.</li>"
            "<li>When a site answers 401 or 403, keeps answering 429, or shows a challenge page, the crawler marks that host blocked and stops. It does not retry from other addresses or with other identities.</li>"
            "<li>It keeps a private cache of fetched pages only to extract and re-check facts. Apart from short quotes, it does not republish them.</li></ul>"
            "<p>The project's tools for downloading a single document follow the same rules. Before 31 December 2026 they did not: they skipped <code>robots.txt</code>, one tried a second time after a refusal, and one gave a generic browser name instead of this one. "
            "Lookups on the Internet Archive and Wikimedia Commons use those sites' public interfaces, outside these rules.</p>",
            "<h2 id='other'>Pages the crawler did not read</h2>"
            "<p>Not everything in the database came through the crawler, and some of it comes from sites that had refused the crawler:</p><ul>"
            f"<li><strong>Internet Archive copies.</strong> {n_archived:,} sources are archived copies. For some makers, including Dyson, Samsung, Xiaomi and BISSELL, we used them because the live site refused the crawler.</li>"
            "<li><strong>An ordinary web browser.</strong> Some pages, including ones from Shark, Dyson, BISSELL and Dreame, were opened one at a time in a browser, and their text was saved. "
            "Shark, Dyson and BISSELL had refused the crawler by then.</li>"
            "<li><strong>Single saves.</strong> Some Shark product pages were opened in a browser and then saved with one plain request each, outside the crawler.</li></ul>"
            "<p>Notes in <code>data/sources/</code> usually say how a source was read.</p>",
            "<h2 id='stop'>Ask it to stop</h2>"
            "<p>Add a <code>Disallow</code> rule for <code>vacuumwikibot</code> to your <code>robots.txt</code>, or "
            f"{ISSUES}. Opt-outs are permanent and listed below.</p>",
            "<h2 id='optout'>Opt-out list</h2>", opt_html]
        self.write("bot.html", "VacuumWikiBot (draft)", "".join(bot), [("index.html", "Home"), (None, "Crawler (draft)")], desc="Draft crawler information page.", draft=True)
        mm = ["<h1>Missing a model?</h1>",
            "<p>The wiki lists models only when a maker's own page, manual or listing prints the model number. "
            "Many models start as <strong>Tier C</strong> pages: the model number and the quote that shows it, nothing else, and no search-engine indexing. "
            "They gain specs (Tier B, then hand-checked Tier A) when a readable official source turns up.</p>",
            "<h2 id='report'>Tell us about it</h2>",
            "<p>Open a <strong>Missing model</strong> issue in the project repository (the form asks for the brand, the model number exactly as printed, "
            "and a link to the maker's own page or manual). Please do not send parts-store or reseller listings as the only source.</p>",
            "<h2 id='how'>How a model is added</h2><ol>"
            "<li><code>tools/gap_report.py</code> compares each brand's public official list with the wiki and writes <code>reports/model-gaps.md</code>.</li>"
            "<li><code>tools/add_model.py</code> adds a missing model as Tier C, with the listing's own wording as the quote.</li>"
            "<li>Specs are added only with verbatim quotes from a registered source; <code>tools/validate.py</code> checks every quote.</li></ol>",
            f"<p>See <a href='{h('methodology.html')}'>Method and tiers</a> for what each tier means.</p>"]
        self.write("missing-model.html", "Missing a model?", "".join(mm), [("index.html", "Home"), (None, "Missing a model?")], desc="How to report a vacuum model the wiki does not list yet.")

    def build_all_pages(self):
        features.prepare(self)  # phase 5 feature indexes (site/features.py)
        self.draft_pages()
        self.known_pages()
        self.home()
        self.history_hub()
        self.fittings_page()
        self.unverified_page()
        self.search_page()
        here = "brands/index.html"
        self.index_list(here, "Brands", [
            f'{self.a(here, "brand", br)} <span class="count">{sum(1 for m in self.wiki["models"].values() if m.get("brand")==br)}</span>'
            for br in self.wiki["brands"]
        ], [("index.html", "Home"), (None, "Brands")])
        here = "categories/index.html"
        self.index_list(here, "Machine types", [
            f'{self.a(here, "category", cat, type_label(cat))} <span class="count">{sum(1 for m in self.wiki["models"].values() if m.get("type")==cat)}</span><br><span class="muted">{h(TYPE_INFO.get(cat, ("", ""))[1])}</span>'
            for cat in self.wiki["categories"]
        ], [("index.html", "Home"), (None, "Machine types")])
        here = "manufacturers/index.html"
        self.index_list(here, "Manufacturers", [
            self.a(here, "manufacturer", m["id"])
            for m in sorted(self.wiki["manufacturers"].values(), key=lambda x: x.get("name") or "")
        ], [("index.html", "Home"), (None, "Manufacturers")])
        here = "tech/index.html"
        self.index_list(here, "Tech milestones", [
            self.a(here, "tech_milestone", t["id"])
            for t in sorted(self.wiki["tech"].values(), key=lambda x: x.get("technology") or "")
        ], [("index.html", "Home"), (None, "Tech")])
        here = "chemicals/index.html"
        self.index_list(here, "Chemicals", [
            self.a(here, "chemical", c["id"])
            for c in sorted(self.wiki["chemicals"].values(), key=lambda x: x.get("name") or "")
        ], [("index.html", "Home"), (None, "Chemicals")])
        here = "bags/index.html"
        self.index_list(here, "Bag types", [
            f'{self.a(here, "bag_type", c["id"])} ({h(c.get("code"))})'
            for c in sorted(self.wiki["bags"].values(), key=lambda x: x.get("code") or "")
        ], [("index.html", "Home"), (None, "Bag types")])
        for m in self.wiki["models"].values():
            self.model_page(m)
        for f in self.wiki["families"].values():
            self.family_page(f)
        for br in self.wiki["brands"]:
            self.brand_page(br)
        for cat in self.wiki["categories"]:
            self.category_page(cat)
        for m in self.wiki["manufacturers"].values():
            self.manufacturer_page(m)
        for e in self.wiki["events"].values():
            self.event_page(e)
        for t in self.wiki["tech"].values():
            self.tech_page(t)
        for c in self.wiki["chemicals"].values():
            self.chemical_page(c)
        for bag in self.wiki["bags"].values():
            self.bag_page(bag)
        for c in self.wiki["clusters"].values():
            self.cluster_page(c)
        self.about_page()
        self.recalls_page()
        self.parts_finder_page()
        self.compare_page()
        features.build_pages(self)
        self.videos_page()
        self.all_pages()
        self.random_page()
        self.not_found_page()


# ---------------------------------------------------------------------------
# Search index, SQLite, data.json
# ---------------------------------------------------------------------------

_INFOBOX_RE = re.compile(r'<(table class="infobox"|aside class="infobox-pic")')
_LEAD_P_RE = re.compile(r'<p(?: class="(summary|lede)")?>')


def mark_lead(body: str) -> str:
    """Tag the lead paragraph that follows the infobox (class "lead-p") so narrow screens can show it first
    (CSS reorders the lead above the infobox, as Wikipedia's mobile view does). Only the first infobox in the
    first part of the page counts."""
    m = _INFOBOX_RE.search(body)
    if not m or m.start() > 4000:
        return body
    end = body.find("</table>" if m.group(1).startswith("table") else "</aside>", m.end())
    if end < 0:
        return body
    lp = _LEAD_P_RE.search(body, end)
    if not lp or "<h2" in body[end:lp.start()]:
        return body
    cls = lp.group(1)
    tag = f'<p class="{cls} lead-p">' if cls else '<p class="lead-p">'
    return body[:lp.start()] + tag + body[lp.end():]


def search_text(doc) -> str:
    bits = [
        doc.get("id") or "",
        doc.get("name") or "",
        doc.get("title") or "",
        doc.get("technology") or "",
        doc.get("brand") or "",
        doc.get("code") or "",
        words(doc.get("type") or "") if doc.get("type") != UNKNOWN_TYPE else "",
        words(doc.get("subtype") or ""),
    ]
    mn = doc.get("model_number")
    if is_claim(mn):
        bits.append(str(mn.get("v")))
    for a in doc.get("aliases") or []:  # label numbers, suffix variants, rating-plate codes
        if is_claim(a):
            bits.append(str(a.get("v")))
    for v in doc.get("variants") or []:
        bits.append(v.get("label") or "")
        if is_claim(v.get("number")):
            bits.append(str(v["number"]["v"]))
        if is_claim(v.get("ean")):
            bits.append(str(v["ean"]["v"]))
    for c in (doc.get("consumables") or []) + (doc.get("parts") or []) + (doc.get("attachments") or []):
        bits.append(c.get("name") or "")
        pn = c.get("part_number") or c.get("type_code")
        if is_claim(pn):
            bits.append(str(pn.get("v")))
    return " ".join(str(x) for x in bits if x).lower()



def stack_tables(body: str) -> str:
    """Give every body cell a data-label from its column header so narrow screens can
    show each row as a labelled card (CSS: table.stack under 600px). Pure markup; no content change."""
    import re as _re
    def one(mt):
        t = mt.group(0)
        head = _re.search(r"<thead>(.*?)</thead>", t, _re.S)
        if not head:
            return t
        labels = [strip_tags(x).strip() for x in _re.findall(r"<th[^>]*>(.*?)</th>", head.group(1), _re.S)]
        if len(labels) < 3:          # two-column tables (spec: value) already fit a phone
            return t
        def row(mr):
            i = [0]
            def cell(mc):
                k = i[0]; i[0] += 1
                lab = labels[k] if k < len(labels) else ""
                tag, attrs = mc.group(1), mc.group(2)
                if "data-label" in attrs or not lab:
                    return mc.group(0)
                return f'<{tag}{attrs} data-label="{h(lab)}">'
            return _re.sub(r"<(td|th)(\b[^>]*)>", cell, mr.group(0))
        pre, rest = t.split("</thead>", 1)
        rest = _re.sub(r"<tr\b.*?</tr>", row, rest, flags=_re.S)
        pre = pre.replace("<table", '<table data-stack="1"', 1) if 'data-stack' not in pre else pre
        return pre + "</thead>" + rest
    return _re.sub(r"<table\b.*?</table>", one, body, flags=_re.S)

def write_search_index(out: Path, wiki, htmlg: Html):
    items = []
    def add(kind, ident, name, href, doc):
        items.append({
            "id": ident,
            "kind": kind,
            "name": name,
            "brand": brand_name(doc.get("brand")) if doc.get("brand") else "",
            "href": href,
            "text": search_text(doc) + (" " + doc["_listed_as"].lower() if doc.get("_listed_as") else ""),
        })
    for m in wiki["models"].values():
        add("model · auto-extracted" if m.get("tier") == "B" else "model", m["id"], m.get("name") or m["id"], page_path("model", m["id"]), m)
    for k in wiki["known"].values():  # Tier C: flagged, points at the noindex list row
        add("known model number only", k["id"], k.get("name") or k["id"], f'known/{k.get("brand")}.html#{k["id"]}', k)
    for f in wiki["families"].values():
        add("family", f["id"], f.get("name") or f["id"], page_path("family", f["id"]), f)
    for m in wiki["manufacturers"].values():
        add("manufacturer", m["id"], m.get("name") or m["id"], page_path("manufacturer", m["id"]), m)
    for e in wiki["events"].values():
        add("history_event", e["id"], e.get("title") or e["id"], page_path("history_event", e["id"]), e)
    for t in wiki["tech"].values():
        add("tech_milestone", t["id"], t.get("technology") or t["id"], page_path("tech_milestone", t["id"]), t)
    for c in wiki["chemicals"].values():
        add("chemical", c["id"], c.get("name") or c["id"], page_path("chemical", c["id"]), c)
    for c in wiki["bags"].values():
        add("bag_type", c["id"], f"{brand_name(c.get('brand'))} bag type {c.get('code') or c['id']}".strip(), page_path("bag_type", c["id"]), c)
    for br in wiki["brands"]:
        items.append({"id": br, "kind": "brand", "name": brand_name(br), "brand": brand_name(br),
                      "href": page_path("brand", br), "text": f"{br} {brand_name(br)}".lower()})
    for cat in wiki["categories"]:
        items.append({"id": cat, "kind": "category", "name": words(cat).title(), "brand": "",
                      "href": page_path("category", cat), "text": words(cat)})
    items.append({"id": "fittings", "kind": "fitting_chart", "name": "Fitting chart", "brand": "",
                  "href": "fittings.html", "text": "fitting hose wand tool diameter caliper"})
    items.append({"id": "unverified", "kind": "page", "name": "Unverified / seller-claimed", "brand": "",
                  "href": "unverified.html", "text": "unverified seller-claimed spec cluster marketplace"})
    items.append({"id": "history", "kind": "timeline", "name": (wiki["timeline"] or {}).get("title") or "History",
                  "brand": "", "href": "history.html", "text": "history timeline vacuum cleaner"})
    items.extend(features.search_items(wiki, htmlg))
    features.enrich_search(items, wiki)
    (out / "search-index.json").write_text(json.dumps(items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (out / "search-index.js").write_text("window.SEARCH_INDEX = " + json.dumps(items, ensure_ascii=False) + ";\n", encoding="utf-8")
    return len(items)


def write_data_json(out: Path, wiki):
    payload = {
        "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources": jsonable(wiki["sources"]),
        "models": {k: jsonable(v) for k, v in wiki["models"].items()},
        "families": {k: jsonable(v) for k, v in wiki["families"].items()},
        "manufacturers": {k: jsonable(v) for k, v in wiki["manufacturers"].items()},
        "history_events": {k: jsonable(v) for k, v in wiki["events"].items()},
        "tech_milestones": {k: jsonable(v) for k, v in wiki["tech"].items()},
        "chemicals": {k: jsonable(v) for k, v in wiki["chemicals"].items()},
        "bag_types": {k: jsonable(v) for k, v in wiki["bags"].items()},
        "spec_clusters": {k: jsonable(v) for k, v in wiki["clusters"].items()},
        "lineage_edges": jsonable(wiki["lineage"]),
        "timeline": jsonable(wiki["timeline"]),
        "fitting_chart": jsonable(wiki["chart"]),
    }
    path = out / "data.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


# Cloudflare Pages rejects any output file over 25 MiB
# (https://developers.cloudflare.com/pages/platform/limits/).
PAGES_FILE_CAP = 25 * 1024 * 1024


def write_sqlite(out: Path, wiki):
    path = out / "wiki.sqlite"
    if path.exists():
        path.unlink()
    gz_path = path.with_name("wiki.sqlite.gz")
    if gz_path.exists():
        gz_path.unlink()
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE pages (id TEXT, kind TEXT NOT NULL, brand TEXT, name TEXT, type TEXT, status TEXT, json TEXT NOT NULL, PRIMARY KEY (kind, id))")
    db.execute("CREATE TABLE claims (page_kind TEXT, page_id TEXT, field TEXT, role TEXT, v TEXT, unit TEXT, src TEXT, loc TEXT, conf TEXT, quote TEXT, derived TEXT, note TEXT)")
    db.execute("CREATE TABLE sources (id TEXT PRIMARY KEY, url TEXT, title TEXT, publisher TEXT, source_type TEXT, retrieved TEXT, sha256 TEXT)")
    db.execute("CREATE TABLE fittings (id TEXT PRIMARY KEY, name TEXT, system TEXT, status TEXT, json TEXT)")
    db.execute("CREATE TABLE fit_relations (a TEXT, b TEXT, relation TEXT, basis TEXT, notes TEXT)")
    db.execute("CREATE TABLE lineage (src TEXT, dst TEXT, rel TEXT, conf TEXT, basis TEXT)")
    db.execute("CREATE INDEX idx_claims_src ON claims(src)")
    db.execute("CREATE INDEX idx_pages_brand ON pages(brand)")
    src_rows = [
        (sid, s.get("url"), s.get("title"), s.get("publisher"), s.get("source_type"), s.get("retrieved"), s.get("sha256"))
        for sid, s in wiki["sources"].items() if isinstance(s, dict)
    ]
    db.executemany("INSERT INTO sources VALUES (?,?,?,?,?,?,?)", src_rows)

    def page_row(d):
        ident = d.get("id") or d.get("kind")
        name = d.get("name") or d.get("title") or d.get("technology") or ident
        return (ident, d.get("kind"), d.get("brand"), name, d.get("type"), d.get("status"),
                json.dumps(jsonable(d), ensure_ascii=False))

    pages = []
    claims = []
    for rel_path, d in wiki["docs"]:
        pages.append(page_row(d))
        ident = d.get("id") or d.get("kind")
        for npath, node, role in walk_nodes(d):
            claims.append((
                d.get("kind"), ident, npath, role,
                None if node.get("v") is None else str(node.get("v")),
                node.get("unit"), node.get("src"), node.get("loc"), node.get("conf"),
                node.get("quote"), node.get("derived"), node.get("note"),
            ))
    db.executemany("INSERT INTO pages VALUES (?,?,?,?,?,?,?)", pages)
    db.executemany("INSERT INTO claims VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", claims)
    if wiki["chart"]:
        db.executemany(
            "INSERT INTO fittings VALUES (?,?,?,?,?)",
            [(f["id"], f.get("name"), f.get("system"), f.get("status"), json.dumps(jsonable(f), ensure_ascii=False))
             for f in wiki["chart"].get("fittings") or []],
        )
        rels = []
        for r in wiki["chart"].get("relations") or []:
            reln = r.get("relation")
            if reln is False:
                reln = "no"
            rels.append((r.get("a"), r.get("b"), str(reln), r.get("basis"), r.get("notes")))
        db.executemany("INSERT INTO fit_relations VALUES (?,?,?,?,?)", rels)
    db.executemany(
        "INSERT INTO lineage VALUES (?,?,?,?,?)",
        [(e.get("from"), e.get("to"), e.get("rel"), e.get("conf"), e.get("basis")) for e in wiki["lineage"]],
    )
    db.commit()
    db.close()
    if path.stat().st_size <= PAGES_FILE_CAP:
        return path
    with open(path, "rb") as src, gzip.open(gz_path, "wb", compresslevel=9) as dst:
        dst.write(src.read())
    path.unlink()
    return gz_path


SITE_BASE = os.environ.get("WIKI_SITE_BASE", "http://localhost:8000")  # the address the site is served from

def write_sitemap(out: Path, wiki, H):
    """A and B model pages, family pages and hub pages, less the ones features.thin_page keeps noindex (stubs, model pages
    without specs, ...). Tier C known/ pages are never listed."""
    urls = ["index.html", "brands/index.html", "categories/index.html", "parts.html", "compare.html", "history.html", "about.html", "recalls.html", "videos.html"]
    urls += [page_path("brand", b) for b in wiki["brands"]] + [page_path("category", c) for c in wiki["categories"]]
    urls += [page_path("model", m["id"]) for m in sorted(wiki["models"].values(), key=lambda x: x["id"]) if m.get("tier", "A") in ("A", "B")]
    urls += [page_path("family", f["id"]) for f in sorted(wiki["families"].values(), key=lambda x: x["id"])]
    urls += features.sitemap_urls(wiki, H)
    urls = [u for u in dict.fromkeys(urls) if (out / u).exists() and not u.startswith("known/") and not features.thin_page(H, u)]
    body = "".join(f"<url><loc>{SITE_BASE}/{html.escape(u)}</loc></url>\n" for u in urls)
    (out / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + body + "</urlset>\n", encoding="utf-8")
    return len(urls)


def write_robots(out: Path):
    (out / "robots.txt").write_text(features.robots_txt(), encoding="utf-8")


def dir_size(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            total += p.stat().st_size
    return total


def fmt_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n/1024:.1f} KiB"
    return f"{n/1024**2:.2f} MiB"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def out_problem(out: Path):
    """Why this build may not empty the output folder, or None. A mistyped --out must not delete someone's files."""
    if not out.exists():
        return None
    if not out.is_dir():
        return f"{out} is a file"
    if out == DEFAULT_OUT or (out / OUT_MARKER).is_file() or not any(out.iterdir()):
        return None
    return f"{out} has files in it that this script did not make"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the vacuum wiki static site from data/ YAML.")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output directory (default: site/out)")
    ap.add_argument("--validate-schema", action="store_true",
                    help="schema-only validation (no quote/cache checks). Uses jsonschema if installed.")
    ap.add_argument("--check-only", action="store_true", help="validate and exit without writing the site")
    args = ap.parse_args(argv)
    out = args.out.resolve()
    if not args.check_only and (problem := out_problem(out)):
        sys.stderr.write(f"refused: {problem}. Choose a new or empty folder for --out.\n")
        return 1

    t0 = time.perf_counter()
    wiki = load_wiki()
    load_s = time.perf_counter() - t0

    schema_errors = []
    if args.validate_schema or args.check_only:
        schema_errors = validate_schema(wiki)
        if schema_errors:
            sys.stderr.write(f"schema errors: {len(schema_errors)}\n")
            for e in schema_errors[:40]:
                sys.stderr.write(f"  {e}\n")
            return 1
        print(f"schema-only validation: {len(wiki['docs'])} files ok (no quote/cache checks)")
        if args.check_only:
            return 0

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / OUT_MARKER).write_text("Made by site/build.py, which empties this folder on each build.\n", encoding="utf-8")

    fold_families(wiki)
    t_html = time.perf_counter()
    htmlg = Html(wiki, out)
    htmlg.build_all_pages()
    shutil.copy(STATIC / "style.css", out / "style.css")
    shutil.copy(STATIC / "search.js", out / "search.js")
    n_img_copied = 0
    if LOCAL_ASSETS:  # local preview/screenshot mode: copy picture bytes from the asset dir (outside git)
        src_img = Path(LOCAL_ASSETS) / "img"
        if not src_img.is_dir():
            sys.stderr.write(f"WIKI_LOCAL_ASSETS={LOCAL_ASSETS} has no img/ directory\n")
            return 1
        shutil.copytree(src_img, out / "img")
        n_img_copied = sum(1 for p in (out / "img").rglob("*") if p.is_file())
    elif (STATIC / "img").exists():  # legacy in-repo copies (should not exist any more; .gitignore blocks them)
        sys.stderr.write("warning: site/static/img exists but pictures belong in R2; not copied (set WIKI_LOCAL_ASSETS to preview)\n")
    referenced = {im.get("file") for ims in wiki["images"].values() for im in ims if im.get("file")}
    not_in_manifest = sorted(f for f in referenced if f not in asset_manifest())
    write_robots(out)
    n_sitemap = write_sitemap(out, wiki, htmlg)
    n_search = write_search_index(out, wiki, htmlg)
    html_s = time.perf_counter() - t_html

    t_sql = time.perf_counter()
    sqlite_path = write_sqlite(out, wiki)
    json_path = write_data_json(out, wiki)
    sql_s = time.perf_counter() - t_sql

    elapsed = time.perf_counter() - t0
    n_html = htmlg.pages_written
    size = dir_size(out)

    print("build complete")
    print(f"  yaml files:     {len(wiki['docs'])}")
    print(f"  models:         {len(wiki['models'])} (tier A {sum(m.get('tier', 'A') == 'A' for m in wiki['models'].values())}, tier B {sum(m.get('tier') == 'B' for m in wiki['models'].values())}; tier C known numbers {len(wiki['known'])})")
    print(f"  sitemap urls:   {n_sitemap}")
    print(f"  families:       {len(wiki['families'])}")
    print(f"  brands:         {len(wiki['brands'])}")
    print(f"  categories:     {len(wiki['categories'])}")
    print(f"  manufacturers:  {len(wiki['manufacturers'])}")
    print(f"  history events: {len(wiki['events'])}")
    print(f"  tech milestones:{len(wiki['tech'])}")
    print(f"  chemicals:      {len(wiki['chemicals'])}")
    print(f"  bag types:      {len(wiki['bags'])}")
    print(f"  spec clusters:  {len(wiki['clusters'])}")
    print(f"  html pages:     {n_html}")
    print(f"  search entries: {n_search}")
    print(f"  sqlite:         {sqlite_path} ({fmt_size(sqlite_path.stat().st_size)})")
    print(f"  data.json:      {json_path} ({fmt_size(json_path.stat().st_size)})")
    print(f"  output size:    {fmt_size(size)}")
    print(f"  pictures:       {len(referenced)} referenced; " + (f"{n_img_copied} files copied from {LOCAL_ASSETS} (local-assets mode)" if LOCAL_ASSETS else "served from R2 via /img/* Pages Function (no bytes in output)"))
    if not_in_manifest:
        print(f"  WARNING: {len(not_in_manifest)} referenced pictures missing from data/assets-manifest.json (run tools/assets_manifest.py): {not_in_manifest[:5]}")
    print(f"  time:           {elapsed:.2f}s (load {load_s:.2f}s, html {html_s:.2f}s, sqlite+json {sql_s:.2f}s)")
    import gap_report
    gap_report.write_report(out, offline=True, log=lambda *_a, **_k: None)
    print("  gap report:     model-gaps.json and model-gaps.md")
    if wiki["unknown_specs"]:
        print("  spec keys without dedicated labels (still rendered): " + ", ".join(sorted(wiki["unknown_specs"])))
    else:
        print("  spec keys without dedicated labels: none")
    if htmlg.unrendered:
        print("  data fields not rendered:")
        for loc, k in htmlg.unrendered[:50]:
            print(f"    {loc}: {k}")
    else:
        print("  data fields not rendered: none (lineage_set records are folded into model/family/manufacturer/tech pages, not standalone HTML)")
    # sanity: private markers
    sample = (out / "index.html").read_text(encoding="utf-8")
    assert "google-analytics" not in sample.lower()
    robots = (out / "robots.txt").read_text(encoding="utf-8")
    if not features.PUBLIC:
        assert 'name="robots" content="noindex,nofollow"' in sample
        assert "Preview build" in sample
        assert "Disallow: /\n" in robots
    else:  # public-ready build (WIKI_PUBLIC=1): known-number lists stay noindex
        assert 'content="index,follow"' in sample
        kn = next((out / "known").glob("*.html"), None)
        assert kn is None or 'noindex' in kn.read_text(encoding="utf-8")
        leaks = public_image_leaks(out)
        if leaks:
            for f, why in leaks[:20]:
                sys.stderr.write(f"  PUBLIC build leak: {f}: {why}\n")
            sys.stderr.write(f"FAIL: {len(leaks)} pages in a WIKI_PUBLIC=1 build still show unlicensed/demo pictures\n")
            return 1
        print("  PUBLIC build: indexable pages, robots.txt allows crawling, no unlicensed/demo pictures (not deployed)")
    oversized = sorted(p for p in out.rglob("*") if p.is_file() and p.stat().st_size > PAGES_FILE_CAP)
    if oversized:
        for p in oversized:
            sys.stderr.write(f"  Cloudflare Pages file cap: {p.relative_to(out)} is {fmt_size(p.stat().st_size)} (limit 25 MiB)\n")
        sys.stderr.write(f"FAIL: {len(oversized)} file(s) over the Cloudflare Pages 25 MiB limit\n")
        return 1
    return 0


DEMO_IMG_MARKERS = (("demo-img", 'class="badge demo-img"'), ("Demo placeholder label", "Demo placeholder, not licensed"),
                    ("img/demo/ picture", "img/demo/"), ("img/manual/ manual-page render", "img/manual/"))


def public_image_leaks(out: Path):
    """[(page, reason)] for rendered pages that would show an unlicensed demo picture or label (public builds must have none)."""
    unl = {im.get("file") for f in (DATA / "images").rglob("*.yaml") for im in ((yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("images") or [])
           if im.get("license") == "unlicensed-demo" and im.get("file")}
    bad = []
    for p in out.rglob("*.html"):
        t = p.read_text(encoding="utf-8", errors="replace")
        for why, needle in DEMO_IMG_MARKERS:
            if needle in t:
                bad.append((str(p.relative_to(out)), why)); break
        else:
            for src in re.findall(r'<img[^>]+src="([^"]+)"', t):
                tail = src.split("img/", 1)
                if len(tail) == 2 and ("img/" + tail[1]) in unl:
                    bad.append((str(p.relative_to(out)), f"unlicensed picture {src}")); break
    return bad


# phase 5 features live in site/features.py; they read helpers from this module
sys.path.insert(0, str(Path(__file__).resolve().parent))
import features  # noqa: E402
features.B = sys.modules[__name__]

if __name__ == "__main__":
    sys.exit(main())
