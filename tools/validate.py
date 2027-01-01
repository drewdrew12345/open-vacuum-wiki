#!/usr/bin/env python3
"""Validate all wiki data.

  python3 tools/validate.py                 # schema + provenance + status report
  python3 tools/validate.py --spot 15       # + spot-check 15 random claims (cache)
  python3 tools/validate.py --spot 15 --live  # re-download each spot-checked source first

Checks per file: (1) JSON Schema; (2) every claim/ref: src registered, cached text
exists, quote occurs in the source (on the stated page), claim value occurs in
quote unless `derived`; (3) computed status (full/partial/stub) vs declared status.
"""
import os, sys, glob, json, random, re, argparse, hashlib, subprocess, tempfile, datetime
import yaml, jsonschema, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from srctext import find, find_exact, value_in_quote, norm, pages, ROOT
import history_checks, copycheck
from page_status import RANK, compute_status, walk
import sources as source_registry

SCHEMA = yaml.safe_load(open(os.path.join(ROOT, "schema", "wiki.schema.yaml")))
REG = source_registry.load_sources(include_auto=True)
AUTO_SRC = {sid: brand for sid, (brand, _entry) in source_registry.load_auto().items()}
CRAWL = yaml.safe_load(open(os.path.join(ROOT, "tools", "crawl_brands.yaml")))
MFR_HOSTS = {b: set(c.get("hosts") or []) for b, c in CRAWL.items()}
B_METHODS = {"jsonld", "spec_table", "data_layer", "shopify_json", "page_title", "url", "sitemap"}
KIND_DEF = {"family": "family", "model": "model", "bag_type": "bag_type", "fitting_chart": "fitting_chart", "spec_cluster": "spec_cluster",
            "history_event": "history_event", "manufacturer": "manufacturer", "tech_milestone": "tech_milestone", "lineage_set": "lineage_set", "timeline": "timeline", "chemical": "chemical", "recall": "recall", "part_listings": "part_listings", "image_set": "image_set", "video_set": "video_set"}

def validator_for(kind):
    s = dict(SCHEMA); s.pop("oneOf", None); s["$ref"] = "#/$defs/" + KIND_DEF[kind]
    return jsonschema.Draft202012Validator(s)
VALIDATORS = {k: validator_for(k) for k in KIND_DEF}
SRC_VALIDATOR = jsonschema.Draft202012Validator({**{k: v for k, v in SCHEMA.items() if k != "oneOf"}, "$ref": "#/$defs/source"})

_PAGE = {}
def cached_page_text(url):
    """normalised text of the crawler's cached copy of url (None if not cached on this machine)"""
    if url in _PAGE: return _PAGE[url]
    import hashlib, html as _H
    from urllib.parse import urlsplit
    h = urlsplit(url).netloc; fp = os.path.join(ROOT, "cache", "crawl", h, hashlib.sha1(url.encode()).hexdigest() + ".body")
    t = None
    if os.path.exists(fp):
        raw = _H.unescape(open(fp, "rb").read().decode("utf-8", "replace"))
        t = norm(re.sub(r"<[^>]+>", " ", raw)) + " " + norm(raw)
        t += " " + norm(raw.replace('\\"', '"').replace("\\/", "/"))  # values inside embedded JSON
    _PAGE[url] = t; return t

def check_auto_node(node, kind, brand, path=""):
    """Tier B rules: provenance present, registered auto source on a manufacturer-owned host, value stated in the
    recorded label/value text. No hand quote verification; if the crawler cache is present the value must appear on the cached page."""
    from urllib.parse import urlsplit
    errs = []; sid = node["src"]; s = REG.get(sid)
    if sid not in AUTO_SRC: return [f"tier B claim cites {sid}, which is not in data/sources-auto/"]
    if AUTO_SRC[sid] != brand: errs.append(f"source {sid} is registered for brand {AUTO_SRC[sid]}, page brand {brand}")
    host = urlsplit(s.get("url", "")).netloc
    if host not in MFR_HOSTS.get(brand, set()): errs.append(f"source host {host} is not a manufacturer-owned host for {brand} (tools/crawl_brands.yaml)")
    if node.get("method") not in B_METHODS: errs.append(f"missing/unknown extraction method {node.get('method')!r}")
    if not node.get("retrieved"): errs.append("missing retrieved date")
    if kind == "claim" and not node.get("derived") and not value_in_quote(node["v"], node["quote"]):
        form = type_basis_form_line(node) if _type_basis_path(path) else None  # a type read from the title or a second line
        if not (isinstance(form, str) and value_in_quote(node["v"], form)):
            errs.append(f"value {node['v']!r} not in quote {node['quote'][:60]!r}")
    if kind == "claim" and node.get("method") != "shopify_json":
        txt = cached_page_text(s.get("url", ""))
        if txt is not None:
            raw = node["quote"].split(": ", 1)[-1]
            if norm(raw) not in txt and not value_in_quote(node["v"], txt):
                errs.append(f"value {raw[:40]!r} not found on the cached page {s.get('url')}")
    return errs

def _type_basis_path(path):
    return path == "type_basis" or str(path).endswith(".type_basis")


def type_basis_form_line(node):
    """Form-word line of a split type_basis, or the maker's title, from the registered bytes.

    None when loc is a single line or the bytes are not on this machine. Line
    numbers are the same extractor lines verify_quotes.py checks.
    """
    import verify_quotes
    pair = verify_quotes.type_basis_pair(node.get("loc"))
    titled = verify_quotes.type_basis_title(node.get("loc"))
    if not pair and not titled:
        return None
    entry = REG.get(node.get("src"))
    if not isinstance(entry, dict):
        return None
    data = verify_quotes.evidence_bytes(entry.get("sha256"), {})
    if not data:
        return None
    if titled:
        value = verify_quotes._norm_ws(node.get("v")).casefold()
        return next((t for t in verify_quotes.maker_titles(data) if value and value in t.casefold()), None)
    lines = verify_quotes.extract_lines(data)
    n_form = pair[1]
    if n_form < 1 or n_form > len(lines):
        return None
    return lines[n_form - 1]


STORE_LOC = re.compile(r"(?:store record|product data|page title)\b")
_SAVED = {}
def saved_page_failure(doc, node, path):
    """Why the CI checker (verify_quotes.py) does not accept this claim from the saved page, or None when it does."""
    import verify_quotes as vq
    if doc is None or not vq.evidence_bytes((REG.get(node["src"]) or {}).get("sha256"), {}):
        return "the saved page is not on this machine, so the quote cannot be checked"
    if _SAVED.get("doc") is not doc:  # results of the page last checked
        if "catalog" not in _SAVED: _SAVED["catalog"] = vq.load_brand_catalog(ROOT)
        fails = []
        vq.check_page(doc, REG, {}, fails, catalog=_SAVED["catalog"])
        _SAVED.update(doc=doc, fails={field: reason for _page, field, reason in fails})
    return _SAVED["fails"].get(path)

def _verified_decimal_row(doc, node, path):
    """A labelled numeric row can print a decimal comma where spec_rows records a point."""
    import spec_rows
    if not doc or doc.get("kind") != "model" or not path.startswith("specs.") or not spec_rows.row_loc(node.get("loc")):
        return False
    key = path[len("specs."):]
    if key not in spec_rows.FIELDS or (doc.get("specs") or {}).get(key) is not node:
        return False
    value = str(node.get("v"))
    # No thousands separators, rounding, substring matches or unit conversions.
    if not re.fullmatch(r"[0-9]+\.[0-9]{1,2}", value):
        return False
    comma = re.escape(value.replace(".", ","))
    if not re.search(rf"(?<![\d.,]){comma}(?![\d.,])", node["quote"]):
        return False
    # Require the existing full row check on hash-matched bytes, including model, label and unit.
    return saved_page_failure(doc, node, path) is None


def check_node(node, kind, path="", doc=None):
    errs = []
    sid = node["src"]
    if sid not in REG:
        return [f"unknown source {sid}"]
    # A support card gives the codes on one line and the type in the heading.
    # An accessory card can print the number in the buy button's product SKU.
    # Let the same checks as CI verify the complete claim against the saved bytes.
    if doc and doc.get("kind") == "model" and path:
        import accessory_cards, model_lists
        support = model_lists.is_list(sid, doc.get("brand"))
        if support or accessory_cards.card_loc(node.get("loc")):
            import dom_lint, verify_quotes
            data = verify_quotes.evidence_bytes(REG[sid].get("sha256"), {})
            if not data:
                return [f"no verified saved copy of {sid}"]
            source_type = REG[sid].get("source_type")
            if support:
                return model_lists.problems(path, node, doc, data, verify_quotes.extract_lines(data),
                                            dom_lint.index_document(data)[0], source_type)
            return accessory_cards.problems(path, node, doc, data, sid, source_type)
    if sid in AUTO_SRC:  # a page the crawler saved: fine on a hand-checked page once the saved bytes prove the quote
        why = saved_page_failure(doc, node, path)
        return [f"auto source {sid} on a quote-checked page: {why}"] if why else []
    found = find(sid, node["quote"])
    if found is None:
        errs.append(f"no cached text for {sid}")
    elif not found:
        # Store data is saved escaped ("&" as "&amp;"), so verify_quotes.py, which decodes it, decides.
        if not STORE_LOC.match(str(node.get("loc") or "")) or saved_page_failure(doc, node, path):
            errs.append(f"quote not found in {sid}: {node['quote'][:60]!r}")
    else:
        m = re.match(r"p\.?\s*(\d+)", str(node.get("loc", "")))
        if m and int(m.group(1)) not in found:
            errs.append(f"quote found on p{found} not stated {node.get('loc')} ({sid})")
        elif not find_exact(sid, node["quote"]):
            errs.append(f"quote matches {sid} only ignoring letter case; copy the source's capitalisation: {node['quote'][:60]!r}")
    if kind == "claim" and not node.get("derived") and not value_in_quote(node["v"], node["quote"]):
        form = type_basis_form_line(node) if _type_basis_path(path) else None
        if not (isinstance(form, str) and value_in_quote(node["v"], form)) and not _verified_decimal_row(doc, node, path):
            errs.append(f"value {node['v']!r} not in quote {node['quote'][:60]!r}")
    return errs

def _alias_key(v):
    """search key for a model number: lower case, letters and digits only"""
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())

def alias_checks(d):
    """aliases: each one a sourced claim (schema + provenance checks), distinct from the model number and from each other"""
    errs, seen = [], {_alias_key((d.get("model_number") or {}).get("v"))}
    for i, a in enumerate(d.get("aliases") or []):
        k = _alias_key((a or {}).get("v"))
        if len(k) < 3: errs.append(f"aliases[{i}]: alias {a.get('v')!r} is too short to search on")
        elif k in seen: errs.append(f"aliases[{i}]: alias {a.get('v')!r} repeats the model number or another alias")
        seen.add(k)
    return errs

def load_all():
    docs = []
    for p in sorted(glob.glob(os.path.join(ROOT, "data", "**", "*.yaml"), recursive=True)):
        if p.endswith("sources.yaml") or p.endswith("source-archives.yaml") or os.sep + "sources-auto" + os.sep in p or os.sep + "sources" + os.sep in p: continue
        d = yaml.safe_load(open(p))
        docs.append((os.path.relpath(p, ROOT), d))
    return docs

KNOWN_IDS = set()
from subtypes import SUBTYPES  # allowed subtypes per type (None/absent always allowed)
# category-specific spec fields -> types they belong to (warning if used elsewhere)
_C = {"central"}; _W = {"wet_dry", "wet_clean", "carpet_cleaner"}; _R = {"robot"}; _S = {"steam_mop", "wet_clean", "carpet_cleaner"}; _F = {"floor_scrubber", "wet_clean", "carpet_cleaner"}
CATEGORY_FIELDS = {**{k: _C for k in ("air_watts", "coverage_sqft", "tubing_diameter_in", "inlet_hose_length_ft", "dirt_capacity_gal", "motor_stages")},
                   **{k: _W for k in ("tank_capacity_gal", "peak_hp", "blower", "dust_class", "sealed_pressure", "airflow_ls")},
                   "suction_pa": _R | {"wet_clean"},
                   **{k: _R for k in ("battery_wh", "bin_capacity", "control_method", "wifi_band", "mapping", "obstacle_avoidance", "dock",
                                      "scheduled_cleaning", "selective_room_cleaning", "virtual_wall_limit",
                                      "cleaning_modes", "suction_levels", "path_adjustment",
                                      "cliff_sensors", "carpet_detection", "robot_brush_features", "suction_inlet", "robot_body_diameter_in",
                                      "high_pile_rug_avoid_above_mm", "threshold_crossing_mm",
                                      "robot_body_height_mm", "window_grip_lab_max_pa", "window_area_per_fill_lab", "edge_sensor_response_lab",
                                      "voice_notification_languages", "window_protection_system", "window_edge_mode",
                                      "direct_connection", "mopping", "mop_cleaning",
                                      "vacuum_only_wood_tile_min", "vacuum_mop_standard_water_min")},
                   **{k: _S for k in ("water_tank_capacity", "steam_temp", "heat_up_time", "boiler_capacity", "clean_tank_capacity", "dirty_tank_capacity")},
                   **{k: _F for k in ("solution_tank", "recovery_tank", "cleaning_path", "squeegee_width", "battery_system", "brush_deck", "productivity", "run_time_h")}}
# Kärcher CV, HV, BVL and KIRA and Numatic dry machines also publish air flow in l/s.
CATEGORY_FIELDS["airflow_ls"] = _W | {"upright", "handheld", "canister", "backpack", "robot"}
CATEGORY_FIELDS["tank_capacity_gal"] = _W | {"ash_vacuum"}  # an ash vacuum has a drum like a shop vac
CATEGORY_FIELDS["water_tank_capacity"] = _S | _R  # includes onboard water tanks in mopping robots
CATEGORY_FIELDS["clean_tank_capacity"] = _S | _R  # BISSELL and the makers of self-washing docks print a robot's clean tank
CATEGORY_FIELDS["dirty_tank_capacity"] = _S | {"handheld"}  # window vacs (handheld/window_vac) have a dirty-water container
for field in ("heated_airflow_c", "light_source", "dust_cup_design", "mattress_sensor", "ultrasonic_feature", "suction_inlet_width_mm"):
    CATEGORY_FIELDS[field] = {"mattress_vacuum"}
for field in ("low_gear_suction_kpa", "peak_suction_kpa", "handheld_functions"):
    CATEGORY_FIELDS[field] = {"handheld"}
for field in ("suction_kpa", "mounting"):
    CATEGORY_FIELDS[field] = {"wet_dry"}
for field in ("suction_control", "storage_park_system", "suction_wand"):
    CATEGORY_FIELDS[field] = {"canister"}
for field in ("dustpan_capacity_l", "dustpan_capacity_min_l", "dry_pickup_materials"):
    CATEGORY_FIELDS[field] = {"vacuum_dustpan"}
for field in ("steam_indicator", "steam_lock"):
    CATEGORY_FIELDS[field] = {"steam_mop"}
for field in ("dirt_response", "dirt_indicator", "area_per_charge_sqft", "voice_notifications",
              "pickup_materials", "combined_cleaning", "self_cleaning",
              "downward_force_n", "roller_spray_holes", "water_adjustment_levels"):
    CATEGORY_FIELDS[field] = {"wet_clean"}
for field in ("hood", "brush_roll_design", "handle_design", "cord_design", "floor_guards", "edge_cleaning_side"):
    CATEGORY_FIELDS[field] = {"upright"}
METHODS = {"dry_vacuum", "water_rinse_extraction", "roller_extraction", "encapsulation", "absorbent_compound", "dry_foam", "rotary_shampoo", "bonnet", "steam", "scrub_dry", "wet_dry_pickup"}

# words that let a quote count as naming the method in the OEM's own terms
METHOD_TERMS = {"dry_vacuum": r"vacuum|suction", "water_rinse_extraction": r"extract|injection|rinse", "roller_extraction": r"roller|extract",
                "encapsulation": r"encapsul", "absorbent_compound": r"compound|powder|absorb", "dry_foam": r"foam", "rotary_shampoo": r"rotary|shampoo",
                "bonnet": r"bonnet|pad", "steam": r"steam", "scrub_dry": r"scrub", "wet_dry_pickup": r"wet"}
def category_checks(d, all_ids):
    """returns (errors, warnings) for type/subtype/category-field/cleaning-method rules"""
    E, W = [], []
    t, st = d.get("type"), d.get("subtype")
    if st and st not in SUBTYPES.get(t, set()): E.append(f"subtype {st} not allowed for type {t}")
    for k in (d.get("specs") or {}):
        if k in CATEGORY_FIELDS and t not in CATEGORY_FIELDS[k] | {"mixed"}: W.append(f"spec {k} is a {'/'.join(sorted(CATEGORY_FIELDS[k]))} field used on type {t}")
    if d.get("kind") == "model":  # scope guard: parked/excluded product kinds (see progress.md "Scope")
        for sid in d.get("sources") or []:
            if REG.get(sid, {}).get("source_type") != "oem_manual": continue  # web pages open with site menus
            fp = os.path.join(ROOT, "cache", "txt", sid + ".txt")
            if os.path.exists(fp):
                head = open(fp, errors="replace").read(1500)
                m = re.search(r"air purifier|pressure washer|humidifier|pool cleaner|electrostatic sprayer", head, re.I)
                if m: E.append(f"source {sid} opens with '{m.group(0)}' - parked/excluded product kind, not a vacuum page")
    if d.get("use_surface") and t not in ("wet_clean", "carpet_cleaner"): W.append("use_surface is meant for wet_clean / carpet_cleaner pages")
    cm = d.get("cleaning_methods") or []
    for i, c in enumerate(cm + list(d.get("method") or [])):
        q = (c.get("claim") or {}).get("quote") or ""
        if len(q.split()) < 3: E.append(f"cleaning method {c['method']}: quote '{q}' is under 3 words (give the sentence, not a keyword)")
        if c.get("basis") not in ("oem_term", "editorial"): E.append(f"cleaning method {c['method']}: basis must be oem_term or editorial")
        elif c["basis"] == "oem_term" and not re.search(METHOD_TERMS.get(c["method"], "$^"), q, re.I):
            E.append(f"cleaning method {c['method']}: basis oem_term but the quote has no method term (/{METHOD_TERMS.get(c['method'])}/); use basis editorial")
        elif c["basis"] == "editorial" and (c.get("claim") or {}).get("conf") == "high": E.append(f"cleaning method {c['method']}: editorial classification cannot be conf high")
        if c.get("heated") is not None and c["method"] != "water_rinse_extraction": E.append(f"cleaning method {c['method']}: heated only applies to water_rinse_extraction")
    if len({(c["method"], c["via"]) for c in cm}) != len(cm): E.append("duplicate cleaning_methods entry")
    for i, cw in enumerate(d.get("converts_with") or []):
        if not any(c["method"] == cw["method"] and c["via"] in ("conversion_kit", "accessory") for c in cm):
            E.append(f"converts_with[{i}] method {cw['method']} has no matching cleaning_methods entry via conversion_kit/accessory")
        if cw.get("kit_part") and cw["kit_part"] not in all_ids: E.append(f"converts_with[{i}].kit_part unknown id {cw['kit_part']}")
    links = list(d.get("chemical_for") or []) + [l for c in (d.get("consumables") or []) for l in (c.get("chemical_for") or [])]
    for l in links:
        tg = l["target"]
        if not (tg in METHODS or tg in all_ids or tg.startswith("brand:")): E.append(f"chemical_for target {tg} is not a method, page id or brand:")
    return E, W
IMG_MAX_BYTES = 150 * 1024
import imagetypes
NONPHOTO_WORDS = re.compile(r"data ?sheet|spec(ification)? sheet|schematic|diagram|exploded|\blogo\b|wordmark|manual page|cover of the|parts list|-(manual|guide|datasheet|spec)[\w-]*-p\d+(-l)?\.jpg$", re.I)
from assetlib import load_manifest, local_assets, sha256_file
ASSETS = load_manifest(); LOCAL_ASSETS = local_assets()
LAUNCH_MODE = str((yaml.safe_load(open(os.path.join(ROOT, "site", "site.yaml"))) or {}).get("launch_mode", "public")) if os.path.exists(os.path.join(ROOT, "site", "site.yaml")) else "public"
IMG_FREE = {"CC0-1.0", "PD", "PD-self", "PD-US-gov"}
IMG_ATTRIB = {"CC-BY-2.0", "CC-BY-2.5", "CC-BY-3.0", "CC-BY-4.0", "CC-BY-SA-2.0", "CC-BY-SA-2.5", "CC-BY-SA-3.0", "CC-BY-SA-4.0"}
def image_checks(d, targets):
    """licence rules for data/images/*.yaml (reports/copyright.md sections 3 and 8). Schema already rejects NC/ND licences."""
    E = []
    if (d.get("target_kind"), d.get("target")) not in targets: E.append(f"target {d.get('target_kind')} {d.get('target')} does not exist")
    for i, im in enumerate(d.get("images") or []):
        p = f"images[{i}]"; lic = im.get("license"); k = im.get("kind")
        # picture bytes live in R2 (not git): check the tracked manifest; in local-assets mode also check the bytes on disk
        f = im.get("file") or ""; me = ASSETS.get(f)
        if not f.startswith("img/"): E.append(f"{p}: file must be an img/... asset key (no hotlinks)")
        if me is None: E.append(f"{p}: {f} not in data/assets-manifest.json (pictures are stored in R2; run tools/assets_manifest.py)")
        else:
            if me["size"] > IMG_MAX_BYTES: E.append(f"{p}: file is {me['size']} bytes, over the {IMG_MAX_BYTES} byte cap")
            if im.get("sha256") and me.get("sha256") != im["sha256"]: E.append(f"{p}: sha256 differs from data/assets-manifest.json")
            if me.get("image_type") and me["image_type"] != imagetypes.image_type(im): E.append(f"{p}: image_type {imagetypes.image_type(im)} differs from data/assets-manifest.json ({me['image_type']}); run tools/assets_manifest.py")
        if LOCAL_ASSETS:
            fp = os.path.join(LOCAL_ASSETS, f)
            if not os.path.isfile(fp): E.append(f"{p}: {fp} missing in local asset dir")
            elif me is not None and (os.path.getsize(fp) != me["size"] or sha256_file(fp) != me["sha256"]): E.append(f"{p}: {fp} differs from manifest (re-run tools/assets_manifest.py)")
        if re.search(r"(^|-)(NC|ND)(-|$)", str(lic or "")): E.append(f"{p}: NC/ND licence not allowed")
        if lic in IMG_ATTRIB:
            if not im.get("license_url"): E.append(f"{p}: {lic} needs license_url")
            if not (im.get("author") or "").strip() or not (im.get("attribution") or "").strip(): E.append(f"{p}: {lic} needs author and attribution")
        if k == "commons" and lic not in IMG_FREE | IMG_ATTRIB: E.append(f"{p}: Commons files must be CC0/PD/CC BY/CC BY-SA, got {lic}")
        if k == "commons" and not str(im.get("source_url", "")).startswith("https://commons.wikimedia.org/wiki/File:"): E.append(f"{p}: Commons source_url must be the file description page")
        if k in ("press_kit", "permission", "user") and not (im.get("permission_note") or "").strip(): E.append(f"{p}: {k} image needs permission_note (where the licence/permission is recorded)")
        if lic in ("press-kit", "permission") and k not in ("press_kit", "permission"): E.append(f"{p}: licence {lic} only with kind press_kit/permission")
        if k == "ai_illustration" and "illustration" not in (im.get("depicts") or "").lower(): E.append(f"{p}: AI images must say 'illustration' in depicts and never stand in for a real model photo")
        if k == "ai_illustration" and d.get("target_kind") == "model": E.append(f"{p}: AI illustrations are not allowed on model pages")
        if not (im.get("depicts_basis") or "").strip() and k in ("commons", "demo_web", "patent", "pd_archive"): E.append(f"{p}: {k} image needs depicts_basis (why it shows this product)")
        if not (im.get("alt") or "").strip(): E.append(f"{p}: alt text required")
        # what the picture is (tools/imagetypes.py): only a real photo may be a lead picture
        it = im.get("image_type")
        if it is None: E.append(f"{p}: image_type missing (run tools/imagetypes.py stamp)")
        elif it not in imagetypes.TYPES: E.append(f"{p}: unknown image_type {it}")
        elif it != imagetypes.derive({k: v for k, v in im.items() if k != "image_type"}) and imagetypes.derive({k: v for k, v in im.items() if k != "image_type"}) != "photo":
            E.append(f"{p}: image_type {it} contradicts the rules (they say {imagetypes.derive(im | {'image_type': None})}); fix tools/image_types.yaml")
        fb = imagetypes.LEAD_FALLBACK.get(d.get("target_kind"), [])
        if im.get("role") == "lead" and imagetypes.image_type(im) not in imagetypes.LEAD_TYPES and imagetypes.image_type(im) not in fb:
            E.append(f"{p}: {f} is a {imagetypes.image_type(im)} but role lead; only a photo may lead a page (make it gallery, or leave the page without a lead)")
        says = " ".join(str(im.get(k) or "") for k in ("depicts", "alt")) + ("" if f.startswith(("img/demo/pdfphotos/", "img/rollup/demo--pdfphotos--")) else " " + os.path.basename(f))  # pdfphotos/ names (and their rollup copies) carry the source document id
        if (im.get("role") == "lead" or imagetypes.image_type(im) == "photo") and NONPHOTO_WORDS.search(says) and imagetypes.image_type(im) not in fb:
            E.append(f"{p}: {f} is typed {imagetypes.image_type(im)}/{im.get('role')} but its caption or file name says '{NONPHOTO_WORDS.search(says).group(0)}'; type it (tools/image_types.yaml) and keep it out of the lead")
        wmax = 800 if im.get("role") == "lead" else 480
        if im.get("width") and max(int(im["width"]), int(im.get("height") or 0)) > wmax: E.append(f"{p}: {im['width']}x{im.get('height')} px is over the {wmax} px cap for a {im.get('role') or 'gallery'} picture")
        # demo placeholders (manufacturer/retailer photos): only on the private demo build, always flagged, never at launch
        if lic == "unlicensed-demo":
            if LAUNCH_MODE != "demo": E.append(f"{p}: unlicensed-demo picture not allowed with launch_mode {LAUNCH_MODE} (site/site.yaml); replace or remove it (tools/launch_check.py lists them)")
            if k != "demo_web": E.append(f"{p}: unlicensed-demo pictures must be kind demo_web")
            if not (im.get("source_url") and im.get("retrieved") and im.get("original_url") and (im.get("publisher") or "").strip()): E.append(f"{p}: demo picture needs source_url, original_url, publisher and retrieved")
        if k == "demo_web" and lic != "unlicensed-demo": E.append(f"{p}: demo_web pictures must carry license unlicensed-demo")
        if k == "commons" and lic == "unlicensed-demo": E.append(f"{p}: Commons pictures carry their Commons licence")
        if k == "patent":
            if lic not in ("PD", "PD-US-gov"): E.append(f"{p}: patent drawings must be PD / PD-US-gov")
            if not (im.get("patent_number") and im.get("patent_date") and (im.get("license_note") or "").strip()): E.append(f"{p}: patent drawing needs patent_number, patent_date and license_note")
            elif not str(im["patent_number"]).startswith("US"): E.append(f"{p}: only US patents (37 CFR 1.71) are accepted as public domain here")
            elif int(str(im["patent_date"])[:4]) > datetime.date.today().year - 20: E.append(f"{p}: patent drawing newer than 20 years; not used")
        if k == "pd_archive" and lic not in IMG_FREE: E.append(f"{p}: pd_archive pictures must be CC0/PD")
        if k == "pd_archive" and not (im.get("license_note") or "").strip(): E.append(f"{p}: pd_archive picture needs license_note")
    return E

def video_checks(d, targets):
    """data/videos/*.yaml: link-out only, every entry confirmed by oEmbed (tools/videos.py), notes in our own words."""
    E = []
    tk = d.get("target_kind"); tg = d.get("target")
    if (tk, tg) not in targets: E.append(f"target {tk} {tg} does not exist")
    if d.get("id") != f"{tk.replace('_', '-') if tk else ''}-{tg}": E.append(f"id should be {tk}-{tg}")
    seen = set()
    for i, v in enumerate(d.get("videos") or []):
        p = f"videos[{i}]"; vid = v.get("video_id")
        want = f"https://vimeo.com/{vid}" if v.get("platform") == "vimeo" else f"https://www.youtube.com/watch?v={vid}"
        if v.get("url") != want: E.append(f"{p}: url must be {want}")
        if vid in seen: E.append(f"{p}: duplicate video {vid}")
        seen.add(vid)
        if v.get("verified") is not True or v.get("verified_via") != "oembed": E.append(f"{p}: not verified via oEmbed (run tools/videos.py verify)")
        if v.get("thumbnail_url") and v.get("platform") == "youtube" and vid not in v["thumbnail_url"]: E.append(f"{p}: thumbnail_url is not this video's")
        note = (v.get("note") or "").strip()
        if len(note.split()) < 4: E.append(f"{p}: note must describe the video in our own words")
        t = (v.get("title") or "").lower()
        if note and note.lower() in t or (len(note) > 30 and t and t in note.lower()): E.append(f"{p}: note repeats the title; describe it in own words")
        if not (v.get("match_basis") or "").strip(): E.append(f"{p}: match_basis required (why the title matches this page)")
    return E

ARCH_P = os.path.join(ROOT, "data", "source-archives.yaml")
def archive_checks():
    if not os.path.exists(ARCH_P): return 0
    arch = yaml.safe_load(open(ARCH_P)) or {}
    v = jsonschema.Draft202012Validator({**{k: v for k, v in SCHEMA.items() if k != "oneOf"}, "$ref": "#/$defs/source_archive"})
    n = 0
    for sid, a in arch.items():
        errs = [e.message for e in v.iter_errors(a)] + ([] if sid in REG else ["unknown source id"])
        for e in errs: print(f"ARCHIVE {sid}: {e}"); n += 1
    print(f"wayback snapshots: {sum(1 for a in arch.values() if (a or {}).get('archive_url'))} of {len(arch)} manual-type sources checked")
    return n

def idrefs(d):
    for i, c in enumerate(d.get("consumables") or []):
        if c.get("bag_type"): yield f"consumables[{i}].bag_type", c["bag_type"]
    for k, v in (d.get("fit") or {}).items():
        if k != "notes" and isinstance(v, str): yield f"fit.{k}", v

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--spot", type=int, default=0); ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--live", action="store_true"); ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    docs = load_all()
    fams = {d["id"]: d for _, d in docs if d.get("kind") == "family"}
    for _, d in docs:
        if d.get("kind") == "bag_type": KNOWN_IDS.add(d["id"])
        if d.get("kind") == "fitting_chart": KNOWN_IDS.update(f["id"] for f in d.get("fittings", []))
    ALL_IDS = {d.get("id") for _, d in docs if d.get("id")}
    TARGETS = {(d.get("kind"), d.get("id")) for _, d in docs if d.get("kind") in ("model", "family", "history_event", "tech_milestone", "manufacturer")} | {("brand", d.get("brand")) for _, d in docs if d.get("kind") == "model" and d.get("tier", "A") in ("A", "B")}
    res, all_claims = [], []
    src_errs = 0
    for sid, s in REG.items():
        for e in SRC_VALIDATOR.iter_errors(s):
            print(f"SOURCE {sid}: {e.message}"); src_errs += 1
        if sid in AUTO_SRC and s.get("source_type") != "mfr_product_page_auto":
            print(f"SOURCE {sid}: sources-auto entries must be source_type mfr_product_page_auto"); src_errs += 1
        if sid not in AUTO_SRC and s.get("source_type") == "mfr_product_page_auto":
            print(f"SOURCE {sid}: mfr_product_page_auto belongs in data/sources-auto/"); src_errs += 1
    for path, d in docs:
        kind = d.get("kind")
        tier = d.get("tier", "A") if kind in ("model", "part_listings") else "A"
        r = {"file": path, "kind": kind, "id": d.get("id"), "brand": d.get("brand"), "tier": tier, "schema_errors": [], "prov_errors": [], "claims": 0}
        if tier in ("B", "C") and kind == "model":
            if tier == "B" and not d.get("auto"): r["schema_errors"].append("tier B page needs an auto: {extractor, page_url, retrieved} block")
            if tier == "B" and d.get("family"): r["schema_errors"].append("tier B pages are not attached to quote-checked families")
            if tier == "B" and CRAWL.get(d.get("brand"), {}).get("status") == "tier_c_only": r["schema_errors"].append(f"brand {d.get('brand')} is tier_c_only")
            if not (d.get("model_number") or {}).get("src"): r["schema_errors"].append(f"tier {tier} page needs a sourced model_number")
        if kind == "model" and d.get("type") == "unknown":
            if tier != "C": r["schema_errors"].append(f"type unknown is allowed only on tier C known-number pages (this is tier {tier})")
            for k in ("subtype", "type_basis", "specs", "use_surface", "cleaning_methods", "family"):
                if d.get(k): r["schema_errors"].append(f"type unknown page may not carry {k}")
        if kind == "model" and d.get("aliases"):
            r["schema_errors"] += alias_checks(d)
        if kind not in VALIDATORS:
            r["schema_errors"].append("unknown kind"); res.append(r); continue
        r["schema_errors"] += [f"{'/'.join(map(str, e.path))}: {e.message[:160]}" for e in VALIDATORS[kind].iter_errors(d)]  # += keeps the tier/type checks above
        for cpath, node, ck in walk(d):
            r["claims"] += 1
            qw = len(str(node.get("quote") or "").split())
            if qw > copycheck.QUOTE_FAIL: r["prov_errors"].append(f"{cpath}: quote is {qw} words (cap {copycheck.QUOTE_FAIL}; cut it to the fragment that states the value)")
            elif qw > copycheck.QUOTE_WARN: r["long_quotes"] = r.get("long_quotes", 0) + 1
            if not isinstance(node.get("src"), str): errs = ["bad src"]
            elif tier == "B" or (tier == "C" and node["src"] in AUTO_SRC): errs = check_auto_node(node, ck, d.get("brand"), cpath)
            else: errs = check_node(node, ck, cpath, d)
            if _type_basis_path(cpath):
                form = type_basis_form_line(node)
                if isinstance(form, str) and len(form.split()) > copycheck.QUOTE_FAIL:
                    fw = len(form.split())
                    r["prov_errors"].append(
                        f"{cpath}: type_basis form line is {fw} words (cap {copycheck.QUOTE_FAIL})")
            r["prov_errors"] += [f"{cpath}: {e}" for e in errs]
            st = REG.get(node.get("src"), {}).get("source_type")
            if st in ("retailer_listing", "review_site", "manual_library") and not (kind == "model" and tier == "C" and cpath in ("model_number", "type_basis")):
                r["prov_errors"].append(f"{cpath}: {st} sources are discovery only (Tier C model_number / type_basis), never a spec or a Tier A/B claim")
            if st == "seller_listing_unverified" and kind != "spec_cluster":
                r["prov_errors"].append(f"{cpath}: seller_listing_unverified source used outside a spec_cluster page")
            if kind == "spec_cluster" and cpath.startswith("specs_as_listed") and st != "seller_listing_unverified":
                r["prov_errors"].append(f"{cpath}: specs_as_listed must cite a seller_listing_unverified source")
            if st == "seller_listing_unverified" or node.get("provenance") == "seller_listing_unverified":
                r.setdefault("seller_claimed", 0); r["seller_claimed"] += 1; continue  # never counted as verified
            all_claims.append((path, cpath, node, ck, not errs))
        if kind == "image_set": r["schema_errors"] += image_checks(d, TARGETS)
        if kind == "video_set": r["schema_errors"] += video_checks(d, TARGETS | {("tech_milestone", x.get("id")) for _, x in docs if x.get("kind") == "tech_milestone"})
        if kind not in ("image_set", "video_set"):
            for cp_, run in copycheck.copied_runs(d, {k: v for k, v in REG.items() if v.get("source_type") != "government"}):
                r["prov_errors"].append(f"{cp_}: prose repeats {len(run.split())} words of a cited source verbatim ('{run[:60]}...'); rewrite in own words")
        if kind in ("model", "family", "chemical"):
            ce, cw = category_checks(d, ALL_IDS); r["schema_errors"] += ce
            if cw: r.setdefault("warnings", []).extend(cw)
        if kind in ("model", "family"):
            for cpath2, node2 in idrefs(d):
                if node2 not in KNOWN_IDS: r["schema_errors"].append(f"{cpath2}: unknown id {node2}")
            fam = fams.get(d.get("family")) if kind == "model" else None
            if kind == "model" and tier == "A" and d.get("family") not in fams:
                r["schema_errors"].append(f"family {d.get('family')} not found")
            if kind == "family":
                for m in d.get("models", []):
                    pass
            cs, facts = compute_status(d, fam or {})
            if r["prov_errors"]: cs = "stub" if facts < 5 else min(cs, "partial", key=RANK.get)
            r.update(declared=d.get("status"), computed=cs, facts=facts)
            if RANK[d.get("status", "stub")] > RANK[cs]:
                r["schema_errors"].append(f"declared status {d.get('status')} exceeds computed {cs}")
        res.append(r)
    # aliases (label numbers, suffix variants, rating-plate codes) must not point search at two different machines
    owner = {}
    for path, d in docs:
        if d.get("kind") == "model" and d.get("tier", "A") != "C":
            for c in [d.get("model_number")] + list(d.get("aliases") or []):
                k = _alias_key((c or {}).get("v"))
                if k: owner.setdefault((d.get("brand"), k), set()).add(d["id"])
    for path, d in docs:
        for al in (d.get("aliases") or []) if d.get("kind") == "model" else []:
            ids = owner.get((d.get("brand"), _alias_key(al.get("v"))), set()) - {d["id"]}
            if ids:
                next(r for r in res if r["file"] == path)["schema_errors"].append(f"alias {al.get('v')!r} is also the model number or an alias of {sorted(ids)}")
    # a Tier C known-number row must not repeat a Tier A/B page's model number or alias (review r2: bissell-3624)
    for path, d in docs:
        if d.get("kind") == "model" and d.get("tier", "A") == "C":
            ids = owner.get((d.get("brand"), _alias_key((d.get("model_number") or {}).get("v"))), set()) - {d["id"]}
            if ids:
                next(r for r in res if r["file"] == path)["schema_errors"].append(f"Tier C row duplicates the model number of {sorted(ids)}; drop the row")
            if re.search(r"(?i)\b(vacuum bags|bags \d+ ?pk|foam carpet cleaner|power shot|concentrate|formula|fragrance|carpet cleaner rollers)\b", d.get("name") or ""):
                next(r for r in res if r["file"] == path)["schema_errors"].append(f"Tier C row {d.get('name')!r} names a consumable or chemical, not a machine; drop the row")
    # a family's type must be every member's type, or mixed/null (review r2: dyson-early-dc, miele-swing-h1-unassigned)
    fam_members = collections.defaultdict(list)
    for _, d in docs:
        if d.get("kind") == "model" and d.get("tier", "A") != "C" and d.get("family") and d.get("type"):
            fam_members[d["family"]].append((d["id"], d["type"]))
    for path, d in docs:
        if d.get("kind") == "family" and d.get("type") not in (None, "mixed"):
            off = sorted(f"{m} ({t})" for m, t in fam_members.get(d["id"], []) if t != d["type"])
            if off: next(r for r in res if r["file"] == path)["schema_errors"].append(f"family type {d['type']} but members {off}; use mixed or fix the type")
    n_unq = sum(1 for _, d in docs if d.get("kind") == "model" and d.get("tier", "A") == "A" and not d.get("type_basis"))
    print(f"tier A model pages whose type is not yet quoted (no type_basis; shown as such on the page): {n_unq}")
    hist = history_checks.run(docs, REG, {r["file"]: r for r in res})
    # summary
    models = [r for r in res if r["kind"] == "model"]
    print(f"files: {len(res)}  models: {len(models)}  families: {sum(r['kind']=='family' for r in res)}")
    print(f"pass schema: {sum(not r['schema_errors'] for r in res)}/{len(res)}")
    print(f"all claims sourced+verified: {sum(not r['prov_errors'] for r in res)}/{len(res)}")
    print(f"claims+refs total: {len(all_claims)}  verified: {sum(c[4] for c in all_claims)}  (+ {sum(r.get('seller_claimed', 0) for r in res)} seller-claimed values on spec_cluster pages, never counted as verified)")
    print(f"spec_cluster pages: {sum(r['kind']=='spec_cluster' for r in res)} (accuracy: unverified)")
    by = {}
    for r in models:
        b = by.setdefault(r["brand"], {"full": 0, "partial": 0, "stub": 0}); b[r["computed"]] += 1
    print("model pages by brand (computed status):")
    for b, c in sorted(by.items()): print(f"  {b:10s} full {c['full']:4d}  partial {c['partial']:4d}  stub {c['stub']:4d}  total {sum(c.values())}")
    tsb = collections.Counter((d.get("type"), d.get("subtype") or "-", d.get("brand")) for _, d in docs if d.get("kind") == "model")
    print("model pages by type / subtype / brand:")
    for ty in sorted({k[0] for k in tsb}):
        print(f"  {ty}: {sum(v for k, v in tsb.items() if k[0] == ty)}")
        for sub in sorted({k[1] for k in tsb if k[0] == ty}):
            row = {k[2]: v for k, v in tsb.items() if k[0] == ty and k[1] == sub}
            print(f"    {sub:20s} {sum(row.values()):3d}  " + ", ".join(f"{b} {n}" for b, n in sorted(row.items())))
    cm = collections.Counter(c["method"] for _, d in docs if d.get("kind") in ("model", "chemical") for c in (d.get("cleaning_methods") or d.get("method") or []))
    print(f"cleaning_methods entries: {dict(sorted(cm.items()))}; chemicals: {sum(d.get('kind') == 'chemical' for _, d in docs)}")
    print(f"history: {hist['events']} events, {hist['tech']} tech milestones, {hist['manufacturers']} manufacturers, {hist['lineage_edges']} lineage edges")
    print("  events by type: " + ", ".join(f"{k} {v}" for k, v in sorted(hist["by_type"].items())))
    print("  events by era:  " + ", ".join(f"{k} {v}" for k, v in hist["by_era"].items()))
    print("  date status:    " + ", ".join(f"{k} {v}" for k, v in sorted(hist["date_status"].items())))
    print(f"  pointer-only (encyclopedia) events: {len(hist['pointer_only'])}: {', '.join(hist['pointer_only'])}")
    warns = [(r["file"], w) for r in res for w in r.get("warnings", [])]
    for f, w in warns: print(f"  WARN {f}: {w}")
    tiers = collections.Counter((r.get("tier"), r["brand"]) for r in models)
    print("model pages by tier / brand: " + "; ".join(f"{t}: " + ", ".join(f"{b} {n}" for (tt, b), n in sorted(tiers.items()) if tt == t) + f" (total {sum(n for (tt, _), n in tiers.items() if tt == t)})" for t in "ABC"))
    lq = sum(r.get("long_quotes", 0) for r in res)
    print(f"quotes over {copycheck.QUOTE_WARN} words (warning; cap {copycheck.QUOTE_FAIL}): {lq}")
    print(f"image sets: {sum(r['kind'] == 'image_set' for r in res)}")
    _vs = [d for _, d in docs if d.get("kind") == "video_set"]
    print(f"video sets: {len(_vs)}  videos: {sum(len(d.get('videos') or []) for d in _vs)}  by kind: " + ", ".join(f"{k} {n}" for k, n in sorted(collections.Counter(v.get('kind') for d in _vs for v in d.get('videos') or []).items())))
    src_errs += archive_checks()
    bad = [r for r in res if r["schema_errors"] or r["prov_errors"]]
    if src_errs: print(f"source registry errors: {src_errs}")
    if not a.quiet:
        for r in bad[:40]:
            print("--", r["file"])
            for e in (r["schema_errors"] + r["prov_errors"])[:8]: print("   ", e)
    json.dump({"generated": datetime.datetime.now().isoformat(timespec="seconds"), "results": res, "by_brand": by,
               "history": {k: (dict(v) if isinstance(v, collections.Counter) else v) for k, v in hist.items()}},
              open(os.path.join(ROOT, "reports", "validation.json"), "w"), indent=1)
    if a.spot:
        spot(all_claims, a.spot, a.seed, a.live)
    return 1 if bad or src_errs else 0

def spot(all_claims, n, seed, live):
    rnd = random.Random(seed)
    pool = [c for c in all_claims if c[3] == "claim"]
    pick = rnd.sample(pool, min(n, len(pool)))
    out = ["# Spot-check of %d random claims (%s)" % (len(pick), datetime.datetime.now().strftime("%Y-%m-%d %H:%M %Z")), "",
           "Method: pick random claims; %s; locate the verbatim quote in the source text; confirm the value appears in it; show surrounding context for a human read." %
           ("re-download the source live and compare sha256 to the registered hash" if live else "use cached text"), "",
           "| # | file | field | value | source (page) | live sha match | quote found | value in quote |", "|---|---|---|---|---|---|---|---|"]
    ctxs = []
    fresh = {}
    if live:
        import crawl
        crawler = crawl.Crawler()  # robots.txt, opt-out list and delays apply here too
    for i, (path, cpath, node, ck, ok) in enumerate(pick, 1):
        sid = node["src"]; s = REG[sid]; shamatch = "n/a"
        if live:
            if sid not in fresh:
                try:
                    meta, data = crawler.get(s["url"], fresh=True, accept="*/*")
                    fresh[sid] = hashlib.sha256(data).hexdigest() == s["sha256"] if meta["status"] == 200 else f"fetch failed: HTTP {meta['status']}"
                except Exception as e:
                    fresh[sid] = f"fetch failed: {e}"
            shamatch = fresh[sid]
        pg = find(sid, node["quote"]) or []
        vin = node.get("derived") or value_in_quote(node["v"], node["quote"])
        out.append(f"| {i} | {path} | {cpath} | {node['v']} | [{sid}]({s['url']}) p{pg} | {shamatch} | {'yes' if pg else 'NO'} | {'yes' if vin is True else ('derived: '+vin if vin else 'NO')} |")
        if pg:
            t = pages(sid)[pg[0]-1]; q = norm(node["quote"]); k = t.find(q)
            ctxs.append(f"{i}. **{node['v']}** ← p{pg[0]}: …{t[max(0,k-120):k+len(q)+120]}…")
    out += ["", "## Context around each quote (normalised source text)", ""] + ctxs
    os.makedirs(os.path.join(ROOT, "reports"), exist_ok=True)
    open(os.path.join(ROOT, "reports", "spot-check.md"), "w").write("\n".join(out) + "\n")
    print("\n".join(out[:len(pick)+6]))

if __name__ == "__main__":
    os.makedirs(os.path.join(ROOT, "reports"), exist_ok=True)
    sys.exit(main())
