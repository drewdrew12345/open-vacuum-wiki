"""Phase 5 product features, kept out of build.py so data-coverage work there does not collide.

Hooks called from build.py (each is a few lines there):
  prepare(H)                    – at the start of Html.build_all_pages(); builds lookup indexes
  model_consumable_links(H, here, m) – extra block under a model page's Consumables table
  build_pages(H)                – writes the feature pages, before all.html
  search_items(wiki, H)         – extra search index entries
  sitemap_urls(wiki)            – extra sitemap paths
  model_compare_links(H, here, m) – 'Side-by-side comparisons' block on a model page
  ALL_GROUPS                    – extra all.html groups (dir, label)

Everything here is derived from data already in data/: no new facts are introduced. Where a page groups or
classifies things (for example "HEPA" filters), the grouping rule is stated on the page.
"""
from __future__ import annotations

import collections
import csv
from functools import lru_cache
from pathlib import Path
import json
import re

import html as _html
import posixpath

B = None  # set by build.py to its own module object (see the hook block at the end of build.py)


def h(x) -> str:
    return _html.escape("" if x is None else str(x), quote=True)


def rel(here: str, target: str) -> str:
    return posixpath.relpath(target, start=posixpath.dirname(here) or ".")

ALL_GROUPS = [("consumables", "Bags, belts and filters"), ("compare", "Comparisons"), ("guides", "How-to and troubleshooting")]

KIND_LABEL = {"bag": ("Bag", "Bags"), "belt": ("Belt", "Belts"), "filter": ("Filter", "Filters"),
              "brush_roll": ("Brush roll", "Brush rolls"), "battery": ("Battery", "Batteries"),
              "solution_tank": ("Clean water or solution tank", "Clean water and solution tanks"),
              "recovery_tank": ("Recovery tank", "Recovery tanks"),
              "tank_cap": ("Tank cap", "Tank caps"), "tank_lid": ("Tank lid", "Tank lids"),
              "adapter": ("Adapter", "Adapters"), "end_cap": ("End cap", "End caps")}
KIND_ORDER = list(KIND_LABEL)

# Filter roles from the manufacturer's own part name (keyword rule, stated on the page)
FILTER_ROLES = [
    ("hepa", "HEPA", re.compile(r"\bhepa\b", re.I)),
    ("exhaust", "Exhaust / post-motor", re.compile(r"exhaust|post-motor|airclean", re.I)),
    ("pre_motor", "Pre-motor / motor protection", re.compile(r"pre-?motor|motor (safety|protection)|motor filter|primary|pre-filter|prefilter", re.I)),
    ("foam", "Foam", re.compile(r"\bfoam\b", re.I)),
    ("felt", "Felt", re.compile(r"\bfelt\b", re.I)),
    ("cartridge", "Cartridge / canister", re.compile(r"cartridge|\b\d+ in (hepa )?filter|filter basket", re.I)),
    ("set", "Filter set / kit", re.compile(r"\bset\b|\bkit\b|box", re.I)),
]
# plain-words description of each FILTER_ROLES rule, for readers (the pattern itself is not shown on pages)
ROLE_WORDS = {"hepa": "“HEPA”", "exhaust": "“exhaust”, “post-motor” or “AirClean”",
              "pre_motor": "“pre-motor”, “motor safety”, “motor protection”, “motor filter”, “primary” or “pre-filter”",
              "foam": "“foam”", "felt": "“felt”", "cartridge": "“cartridge”, “filter basket” or a size such as “4 in filter”",
              "set": "“set”, “kit” or “box”"}


def norm_pn(pn) -> str:
    return re.sub(r"[^a-z0-9]", "", str(pn or "").lower())


def slug(s) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", str(s or "").lower())).strip("-")


def cval(c):
    return c.get("v") if isinstance(c, dict) else None


def cons_path(cid: str) -> str:
    return f"consumables/{cid}.html"


# ---------------------------------------------------------------------------------------------- consumables
@lru_cache(maxsize=1)
def printed_numbers():
    """Presentation only. Reviewed titles, descriptions or pages also print these as item codes."""
    with Path(__file__).with_name("printed-store-numbers.csv").open(encoding="utf-8", newline="") as stream:
        return {(r["source"], r["record"], r["number"]) for r in csv.DictReader(stream)}


def store_number(claim):
    """Keep a store's sole SKU distinct from a published part number."""
    if not isinstance(claim, dict):
        return False
    match = re.fullmatch(r"store record (\d+)(?:, fit list)?", str(claim.get("loc", "")))
    return bool(match and (claim.get("src"), match[1], str(claim.get("v"))) not in printed_numbers())


def listing_numbers(models):
    """Some of the same shop listings also appear in the older parts catalogue.

    Require the same maker, number and full listing title. A SKU field in a
    second copy of a catalogue does not establish a printed part number.
    """
    keys = set()
    for model in models:
        for item in (model.get("parts") or []) + (model.get("consumables") or []):
            claim = item.get("part_number")
            if not store_number(claim):
                continue
            title = (item.get("replacement_name") or {}).get("v")
            notes = item.get("notes") or ""
            if not title and notes.startswith("Store title: "):
                title = notes[len("Store title: "):]
            if title:
                keys.add((model["brand"], str(claim["v"]), " ".join(title.split())))
    return keys


def number_link(g):
    return h(("Store number " if g["store"] else "") + g["pn"])


def prepare(H):
    """Index replacement parts by (brand, normalised number)."""
    W = H.wiki
    groups = {}  # cid -> record

    def rec(brand, kind, pn):
        cid = f"{brand}-{slug(pn)}"
        g = groups.get(cid)
        if g is None:
            g = groups[cid] = {"id": cid, "brand": brand, "kinds": collections.Counter(), "pn": str(pn), "names": collections.Counter(),
                               "uses": [], "fam_uses": [], "listings": [], "bag_types": set(), "type_codes": set(), "intervals": []}
        g["kinds"][kind] += 1
        return g

    def add_use(g, doc, item, claim, inherited, via):
        key = (doc["id"], via)
        if any((u["doc"]["id"], u["via"]) == key for u in g["uses"]):
            return
        g["uses"].append({"doc": doc, "item": item, "claim": claim, "inherited": inherited, "via": via})

    for m in W["models"].values():
        fam = W["families"].get(m.get("family")) or {}
        inh = bool(m.get("inherit_from_family") and fam)
        own_cons = B.nonempty_list(m.get("consumables"))
        own_parts = B.nonempty_list(m.get("parts"))
        cons, cons_i = B.merge_list(m.get("consumables"), fam.get("consumables"), inh)
        parts, parts_i = B.merge_list(m.get("parts"), fam.get("parts"), inh)
        for c in cons or []:
            pn = cval(c.get("part_number"))
            if c.get("kind") not in ("bag", "belt", "filter") or not pn:
                continue
            g = rec(m["brand"], c["kind"], pn)
            g["names"][c.get("name") or ""] += 1
            if c.get("bag_type"):
                g["bag_types"].add(c["bag_type"])
            if cval(c.get("type_code")):
                g["type_codes"].add(str(cval(c.get("type_code"))))
            if c.get("interval"):
                g["intervals"].append((m, c["interval"]))
            add_use(g, m, c, c["part_number"], bool(cons_i and c not in own_cons), "consumable")
        for p in parts or []:
            pn = cval(p.get("part_number"))
            if p.get("category") not in KIND_LABEL or not pn:
                continue
            g = rec(m["brand"], p["category"], pn)
            g["names"][p.get("name") or ""] += 1
            add_use(g, m, p, p["part_number"], bool(parts_i and p not in own_parts), "part")
    for f in W["families"].values():
        for c in (f.get("consumables") or []) + (f.get("parts") or []):
            if not c:
                continue
            kind = c.get("kind") if "kind" in c else c.get("category")
            pn = cval(c.get("part_number"))
            if kind not in KIND_LABEL or not pn:
                continue
            g = rec(f["brand"], kind, pn)
            g["names"][c.get("name") or ""] += 1
            if c.get("bag_type"):
                g["bag_types"].add(c["bag_type"])
            if not any(u["doc"]["id"] == f["id"] for u in g["fam_uses"]):
                g["fam_uses"].append({"doc": f, "claim": c["part_number"]})
    store_items = listing_numbers(W["models"].values())
    H.store_listings = set()
    # manufacturer store listings (auto, not checked against a manual) that name models
    for pl in W["part_listings"].values():
        for it in pl.get("items") or []:
            cat = it.get("category")
            claim = it.get("part_number") or {}
            pn = cval(claim)
            if (pn and claim.get("method") == "shopify_json" and claim.get("quote") == f"sku: {pn}"
                    and (pl["brand"], str(pn), " ".join(it["name"].split())) in store_items):
                H.store_listings.add((claim["src"], claim["loc"], pn))
            if cat not in KIND_LABEL or not pn:
                continue
            g = rec(pl["brand"], cat, pn)
            g["names"][it.get("name") or ""] += 1
            g["listings"].append((pl, it))
    for g in groups.values():
        claims = [u["claim"] for u in g["uses"] + g["fam_uses"]]
        claims.extend(it["part_number"] for _, it in g["listings"])
        g["store"] = bool(claims) and all(map(H.is_store_number, claims))
        g["kind"] = g["kinds"].most_common(1)[0][0]
        names = [n for n, _ in g["names"].most_common() if n and n.lower() not in ("filter type",)]
        g["name"] = names[0] if names else KIND_LABEL[g["kind"]][0]
        g["all_names"] = names
        # A store title that needs a qualification cannot establish a filter role on its own.
        qualified = {it["name"]: it["part_number"]["note"] for _, it in g["listings"]
                     if it["part_number"].get("note")}
        g["listing_notes"] = list(dict.fromkeys(qualified.values()))
        role_names = [n for n in names if n not in qualified]
        g["roles"] = [k for k, _, rx in FILTER_ROLES if any(rx.search(n) for n in role_names)] if g["kind"] == "filter" else []
        models = {u["doc"]["id"] for u in g["uses"]}
        for pl, it in g["listings"]:
            models.update(f["model"] for f in it.get("fits") or [] if f.get("model") in W["models"])
        g["n_models"] = len(models)
    H.cons_groups = groups
    H.cons_by_model = collections.defaultdict(list)
    for g in groups.values():
        for u in g["uses"]:
            if g not in H.cons_by_model[u["doc"]["id"]]:
                H.cons_by_model[u["doc"]["id"]].append(g)
        for pl, it in g["listings"]:
            for f in it.get("fits") or []:
                if "model" in f and g not in H.cons_by_model[f["model"]]:
                    H.cons_by_model[f["model"]].append(g)
    H.cons_by_family = collections.defaultdict(list)
    for g in groups.values():
        for u in g["fam_uses"]:
            if g not in H.cons_by_family[u["doc"]["id"]]:
                H.cons_by_family[u["doc"]["id"]].append(g)
    prepare_compare(H)


def cons_title(g) -> str:
    kind = KIND_LABEL[g["kind"]][0].lower()
    nm = g["name"]
    brand = B.brand_name(g["brand"])
    if kind.split()[0] not in nm.lower():
        nm = f"{nm} ({kind})"
    prefix = "store number " if g["store"] else ""
    return f"{brand} {prefix}{g['pn']} · {nm}"


def model_consumable_links(H, here, m) -> str:
    """Under the model's consumables/parts: each number links to its page with a 'used by N other models' count."""
    gs = getattr(H, "cons_by_model", {}).get(m["id"]) or []
    if not gs:
        return ""
    gs = sorted(gs, key=lambda g: (KIND_ORDER.index(g["kind"]), g["pn"]))
    lis = []
    for g in gs:
        others = g["n_models"] - 1
        o = f'used by {others} other model page{"s" if others != 1 else ""}' if others > 0 else "no other model page lists it yet"
        lis.append(f'<li><span class="muted">{h(KIND_LABEL[g["kind"]][0])}</span> <a href="{h(rel(here, cons_path(g["id"])))}" class="pn">{number_link(g)}</a> {h(g["name"])} · <span class="muted">{h(o)}</span></li>')
    return ('<h3 id="consumable-links">What else takes these parts</h3>'
            '<p class="muted">Each number links to a page listing every model page whose source lists the same number, with a quote for each model.</p>'
            '<ul class="plain cons-links">' + "".join(lis) + "</ul>")


def family_consumable_links(H, here, f) -> str:
    gs = getattr(H, "cons_by_family", {}).get(f["id"]) or []
    if not gs:
        return ""
    gs = sorted(gs, key=lambda g: (KIND_ORDER.index(g["kind"]), g["pn"]))
    return ('<p class="section-note">Part pages: ' + ", ".join(
        f'<a href="{h(rel(here, cons_path(g["id"])))}">{number_link(g)}</a>' for g in gs) + "</p>")


def consumable_page(H, g):
    W = H.wiki
    here = cons_path(g["id"])
    kind_s, kind_p = KIND_LABEL[g["kind"]]
    title = cons_title(g)
    b = [f"<h1>{h(title)}</h1>"]
    b.append(H.badges(("type", kind_s), ("type", B.brand_name(g["brand"]))))
    n_a = sum(1 for u in g["uses"] if H.tier(u["doc"]) == "A")
    b.append(f'<p class="lede">{h(B.brand_name(g["brand"]))} {"store" if g["store"] else "part"} number <strong class="pn">{h(g["pn"])}</strong>. '
             f'{g["n_models"]} model page{"s" if g["n_models"] != 1 else ""} on this wiki name it: each row below shows the document and the line where that model\'s source lists this number.</p>')
    meta = []
    if len(g["all_names"]) > 1:
        meta.append("<div>Also listed as: " + "; ".join(h(n) for n in g["all_names"][1:6]) + "</div>")
    meta.extend(f"<p>{h(note)}</p>" for note in g["listing_notes"])
    if g["roles"]:
        meta.append("<div>Filter role: " + ", ".join(h(lab) for k, lab, _ in FILTER_ROLES if k in g["roles"]) +
                    f' <span class="muted">(from words in the maker\'s part name; <a href="{h(rel(here, "consumables/index.html#roles"))}">rule</a>)</span></div>')
    for bt in sorted(g["bag_types"]):
        meta.append(f'<div>Bag type: {H.a(here, "bag_type", bt)} <span class="muted">(shape/system code page)</span></div>')
    for tc in sorted(g["type_codes"]):
        meta.append(f"<div>Type code printed in the source: {h(tc)}</div>")
    if meta:
        b.append('<div class="meta-row">' + "".join(meta) + "</div>")
    b.append('<div class="callout"><strong>About fit.</strong> A row here means that model\'s own source lists this number. '
             'It is not a test fit, and it says nothing about models that are not listed. Check your machine\'s rating plate before ordering.</div>')
    if g["uses"]:
        per = collections.OrderedDict()
        for u in sorted(g["uses"], key=lambda u: (H.tier(u["doc"]), u["doc"].get("name") or "", u["via"])):
            per.setdefault(u["doc"]["id"], []).append(u)
        has_iv = any(x["item"].get("interval") for x in g["uses"])
        rows = []
        for mid, us in per.items():
            d = us[0]["doc"]
            tb = (" " + H.tier_badge(d)) if H.tier(d) == "B" else ""
            names = []
            for u in us:
                nm = u["item"].get("name")
                if nm and nm not in names:
                    names.append(nm)
            inh = " <span class=\"muted\">(from the family manual)</span>" if all(u["inherited"] for u in us) else ""
            cl = "".join(H.order_number(u["claim"]) for u in us)
            iv = "".join(H.claim(u["item"].get("interval"), empty="") for u in us if u["item"].get("interval"))
            rows.append(f'<tr><td>{H.a(here, "model", d["id"])}{tb}</td><td>{h(B.type_singular(d.get("type")) if d.get("type") else "")}</td>'
                        f'<td>{"; ".join(h(n) for n in names)}{inh}</td><td class="pn">{cl}</td>' + (f"<td>{iv}</td>" if has_iv else "") + "</tr>")
        ivh = "<th>Interval</th>" if has_iv else ""
        b.append(f'<h2 id="fits">Model pages that list it ({len(per)})</h2>')
        b.append(f'<div class="table-wrap"><table><thead><tr><th>Model</th><th>Type</th><th>Listed as</th><th>Part or store number (source · quote)</th>{ivh}</tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")
    if g["fam_uses"]:
        b.append("<h2 id=\"families\">Family pages that list it</h2><ul>" + "".join(
            f'<li>{H.a(here, "family", u["doc"]["id"])}</li>' for u in g["fam_uses"]) + "</ul>")
    if g["listings"]:
        b.append('<h2 id="store">Manufacturer store listing</h2>'
                 '<p class="muted"><span class="badge tier-b">auto-extracted</span> The manufacturer\'s own store page for this part. '
                 'The models it names are linked where the wiki has a page of the same brand and exact number.</p><ul>')
        for pl, it in g["listings"]:
            fits = H.listing_models(here, it)
            q = "; ".join(sorted({f["match"]["quote"] for f in it.get("fits") or []}))
            src = it["fits"][0]["match"]["src"] if it.get("fits") else (it.get("part_number") or {}).get("src")
            b.append(f'<li>{H.listing_link(it)}'
                     + (f" · {fits}" if fits else "")
                     + (f'<details class="quote"><summary>quote</summary><blockquote>{h(q)}</blockquote> {H.source_anchor(src)}</details>' if q else "") + "</li>")
        b.append("</ul>")
    # siblings: same brand, same kind
    sib = sorted((x for x in H.cons_groups.values() if x["brand"] == g["brand"] and x["kind"] == g["kind"] and x["id"] != g["id"]),
                 key=lambda x: -x["n_models"])[:12]
    if sib:
        b.append(f'<h2 id="related">Other {h(B.brand_name(g["brand"]))} {h(kind_p.lower())}</h2><ul class="cols">' + "".join(
            f'<li><a href="{h(rel(here, cons_path(x["id"])))}">{number_link(x)}</a> <span class="muted">{h(x["name"])} · {x["n_models"]} model{"s" if x["n_models"] != 1 else ""}</span></li>' for x in sib) + "</ul>")
    b.append(f'<p class="section-note"><a href="{h(rel(here, "consumables/index.html"))}">All bags, belts and filters</a> · <a href="{h(rel(here, "parts.html"))}">Parts finder (by model)</a></p>')
    H.write(here, title, "".join(b), [("index.html", "Home"), ("consumables/index.html", "Bags, belts and filters"), (None, g["pn"])],
            desc=f"{B.brand_name(g['brand'])} {g['pn']} {g['name']}: the {g['n_models']} models whose manufacturer documents list this number, with the quoted line for each.")


def consumables_index(H):
    here = "consumables/index.html"
    W = H.wiki
    groups = list(H.cons_groups.values())
    by_kind = collections.defaultdict(list)
    for g in groups:
        by_kind[g["kind"]].append(g)
    b = ["<h1>Bags, belts, filters and other parts</h1>",
         f'<p class="lede">{len(groups)} part and store numbers for supplies, tanks and other parts. Each listing links to the models identified by the manufacturer. '
         'A store number identifies a product in the maker’s shop. Search for the number or name to see the listed models.</p>',
         '<p class="finder"><label for="cf">Filter </label><input id="cf" type="search" placeholder="part number, brand or model, e.g. 7029AM, Kenmore, HEPA" style="width:min(30rem,100%);padding:.5rem .6rem;font:inherit"> <span id="cc" class="muted"></span></p>',
         '<nav class="toc" aria-label="Kinds">' + " ".join(f'<a href="#k-{k}">{KIND_LABEL[k][1]} ({len(by_kind[k])})</a>' for k in KIND_ORDER if by_kind.get(k)) +
         ' <a href="#bag-types">Bag type codes</a> <a href="#roles">Filter roles</a></nav>']
    for k in KIND_ORDER:
        gs = sorted(by_kind.get(k) or [], key=lambda g: (B.brand_name(g["brand"]), -g["n_models"], g["pn"]))
        if not gs:
            continue
        b.append(f'<h2 id="k-{k}">{KIND_LABEL[k][1]} ({len(gs)})</h2>')
        rows = []
        for g in gs:
            mods = sorted({u["doc"]["id"] for u in g["uses"]})
            lmods = sorted({f["model"] for pl, it in g["listings"] for f in it.get("fits") or [] if f.get("model") in W["models"]} - set(mods))
            allm = mods + lmods
            names = ", ".join(H.a(here, "model", mid) for mid in allm[:4]) + (f' <span class="muted">+{len(allm) - 4} more</span>' if len(allm) > 4 else "")
            if lmods:
                names += ' <span class="badge tier-b" title="named by the manufacturer\'s store listing">store listing</span>'
            if not allm:
                names = '<span class="muted">Store listing with no exact model page</span>'
            role = ", ".join(lab for kk, lab, _ in FILTER_ROLES if kk in g["roles"]) if k == "filter" else ""
            notes = "".join(f'<p class="muted">{h(note)}</p>' for note in g["listing_notes"])
            rows.append(f'<tr data-cf><td>{h(B.brand_name(g["brand"]))}</td><td class="pn"><a href="{h(rel(here, cons_path(g["id"])))}">{number_link(g)}</a></td><td>{h(g["name"])}{notes}</td>'
                        + (f"<td>{h(role)}</td>" if k == "filter" else "") + f'<td>{g["n_models"]}</td><td>{names}</td></tr>')
        rh = "<th>Role</th>" if k == "filter" else ""
        b.append(f'<div class="table-wrap"><table><thead><tr><th>Brand</th><th>Part or store number</th><th>Name in the source</th>{rh}<th>Models</th><th>Model pages</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")
    # bag type codes (system codes such as Miele GN): link to existing hubs
    b.append('<h2 id="bag-types">Bag type codes</h2><p>Some makers name a bag by a system code rather than (or as well as) a part number: Miele GN, TU, CO, U, KK; SEBO bag families; Kenmore Type O and Type Q. '
             'Each code page lists every model whose manual names that code.</p><ul class="cols">')
    for bag in sorted(W["bags"].values(), key=lambda x: (x.get("brand"), x.get("code") or "")):
        n = len(W["bag_users"].get(bag["id"]) or [])
        b.append(f'<li>{H.a(here, "bag_type", bag["id"], B.brand_name(bag.get("brand")) + " " + str(bag.get("code") or bag["id"]))} <span class="count">{n}</span></li>')
    tcs = collections.defaultdict(list)
    for g in groups:
        for tc in g["type_codes"]:
            if not g["bag_types"]:
                tcs[(g["brand"], tc)].append(g)
    for (br, tc), gs in sorted(tcs.items()):
        b.append(f'<li>{h(B.brand_name(br))} Type {h(tc)}: ' + ", ".join(f'<a href="{h(rel(here, cons_path(g["id"])))}">{number_link(g)}</a>' for g in gs) + " <span class=\"muted\">(part-number page)</span></li>")
    b.append("</ul>")
    b.append('<h2 id="roles">How filter roles are assigned</h2><p>The role column is a keyword rule over the part names the manufacturer uses, not a claim about filter grade. '
             'A filter is tagged HEPA only when the maker\'s own name for it says HEPA. Store titles with a caution about the number are excluded from role tags.</p><ul>' + "".join(
                 f"<li><strong>{h(lab)}</strong>: the name contains {h(ROLE_WORDS[k])}</li>" for k, lab, rx in FILTER_ROLES) + "</ul>")
    b.append("""<script>(function(){var q=document.getElementById('cf'),c=document.getElementById('cc'),rs=[].slice.call(document.querySelectorAll('tr[data-cf]'));
function n(s){return s.toLowerCase().replace(/[^a-z0-9 ]/g,'');}rs.forEach(function(r){r._t=n(r.textContent)+' '+r.textContent.toLowerCase().replace(/[^a-z0-9]/g,'');});
function f(){var t=n(q.value).trim(),k=0;rs.forEach(function(r){var ok=!t||t.split(/\\s+/).every(function(w){return r._t.indexOf(w)>=0;});r.style.display=ok?'':'none';if(ok)k++;});c.textContent=k+' of '+rs.length+' numbers';}
q.addEventListener('input',f);var u=new URLSearchParams(location.search).get('q');if(u)q.value=u;f();})();</script>""")
    H.write(here, "Bags, belts and filters", "".join(b), [("index.html", "Home"), (None, "Bags, belts and filters")],
            desc="Find part and store numbers for bags, belts, filters, brush rolls and batteries by model.")


# ---------------------------------------------------------------------------------------------- compare pairs
# ------------------------------------------------------------------ step 2: static comparisons + find wizard
CMP_MAX_PER_MODEL = 4


def claim_text(value) -> str:
    """Format a claim for readers, keeping numbers and quoted strings literal."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return "" if value is None else str(value)


def _sv(c):
    """comparable normalized value string of a spec claim"""
    if not isinstance(c, dict) or c.get("v") in (None, ""):
        return None
    v = claim_text(c.get("v")).strip().lower()
    u = str(c.get("unit") or "").strip().lower()
    if u and not v.endswith(u):
        v += " " + u
    return re.sub(r"\s+", " ", v)


def _prefix(m):
    mn = cval(m.get("model_number")) or ""
    t = norm_pn(mn)
    m2 = re.match(r"[a-z]+\d{1,2}|\d{3}", t)
    return m2.group(0) if m2 else None


def cmp_path(a, b):
    return f"compare/{a}--{b}.html"


def is_doubtful(c):
    """A faithful quote whose value does not make sense for the machine (tools/plausibility.py)."""
    return isinstance(c, dict) and c.get("conf") == "low" and str(c.get("note") or "").startswith("Doubtful:")


def prepare_compare(H):
    W = H.wiki
    eff = {}
    for m in W["models"].values():
        specs = H._eff(m)[0] or {}
        eff[m["id"]] = {k: _sv(v) for k, v in specs.items() if _sv(v)}
    groups = collections.defaultdict(list)
    for m in W["models"].values():
        if m.get("family"):
            groups[("family", m["family"])].append(m["id"])
        else:
            p = _prefix(m)
            if p and m.get("type"):
                groups[("prefix", m.get("brand"), m.get("type"), p)].append(m["id"])
    cands = []
    for key, ids in groups.items():
        if len(ids) < 2 or len(ids) > 40:
            continue
        ids = sorted(ids)
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                a, b = ids[i], ids[j]
                if (W["models"][a].get("type") or "") != (W["models"][b].get("type") or ""):
                    continue  # never pair different kinds of machine (review r2: a handheld against an upright)
                shared = set(eff[a]) & set(eff[b])
                diff = [k for k in shared if eff[a][k] != eff[b][k]]
                if len(shared) >= 3 and diff:
                    cands.append((len(shared) + len(diff), key, a, b, sorted(shared), sorted(diff)))
    cands.sort(key=lambda x: (-x[0], x[2], x[3]))
    per = collections.Counter()
    pairs = []
    for score, key, a, b, shared, diff in cands:
        if per[a] >= CMP_MAX_PER_MODEL or per[b] >= CMP_MAX_PER_MODEL:
            continue
        per[a] += 1
        per[b] += 1
        pairs.append({"a": a, "b": b, "key": key, "shared": shared, "diff": diff})
    pairs.sort(key=lambda p: (p["a"], p["b"]))
    H.compare_pairs = pairs
    H.compare_by_model = collections.defaultdict(list)
    for p in pairs:
        H.compare_by_model[p["a"]].append((p["b"], p))
        H.compare_by_model[p["b"]].append((p["a"], p))


def _mname(H, mid):
    m = H.wiki["models"][mid]
    n = m.get("name") or mid
    bn = B.brand_name(m.get("brand"))
    return n if n.lower().startswith(bn.lower()) else f"{bn} {n}"


def _short(H, mid):
    """brand + model number when the page has one (Tier B product names run to 100+ characters)"""
    m = H.wiki["models"][mid]
    mn = cval(m.get("model_number"))
    if not hasattr(H, "_mn_count"):
        H._mn_count = collections.Counter(norm_pn(cval(x.get("model_number"))) for x in H.wiki["models"].values() if cval(x.get("model_number")))
    if mn and len(_mname(H, mid)) > 40 and H._mn_count[norm_pn(mn)] == 1:
        return f"{B.brand_name(m.get('brand'))} {mn}"
    return _mname(H, mid)


def _tsing(t):
    s = B.type_singular(t)
    return s + " vacuum" if s in ("handheld", "upright", "canister", "stick", "robot", "backpack", "central") else s


def _why(H, here, p):
    k = p["key"]
    if k[0] == "family":
        return f'Both are listed on the {H.a(here, "family", k[1])} family page, so they share a manual or a model-number series.'
    return (f'Both are {h(B.brand_name(k[1]))} {h(_tsing(k[2]))} pages whose model numbers start with '
            f'“{h(k[3].upper())}”. This pairing is the wiki\'s own grouping by model-number prefix, not a manufacturer series claim.')


def model_compare_links(H, here, m) -> str:
    lst = getattr(H, "compare_by_model", {}).get(m["id"])
    if not lst:
        return ""
    items = "".join(f'<li><a href="{h(rel(here, cmp_path(p["a"], p["b"])))}">{h(_short(H, p["a"]))} vs {h(_short(H, p["b"]))}</a> '
                    f'<span class="muted">({len(p["diff"])} of {len(p["shared"])} shared specs differ)</span></li>' for o, p in lst)
    return f'<h2 id="compare">Side-by-side comparisons</h2><ul>{items}</ul>'


def compare_pair_page(H, p):
    a, b = p["a"], p["b"]
    here = cmp_path(a, b)
    W = H.wiki
    ma, mb = W["models"][a], W["models"][b]
    na, nb = _short(H, a), _short(H, b)
    sa, ca, pa, ia = H._eff(ma)
    sb, cb, pb, ib = H._eff(mb)
    sa, sb = sa or {}, sb or {}
    keys = [k for k in list(sa) + [k for k in sb if k not in sa] if _sv(sa.get(k)) or _sv(sb.get(k))]
    rows = []
    for k in keys:
        va, vb = _sv(sa.get(k)), _sv(sb.get(k))
        if va and vb:
            st = '<span class="cmp-same">same</span>' if va == vb else '<strong class="cmp-diff">differs</strong>'
        else:
            st = '<span class="muted">only one page states it</span>'
        g = B.GLOSS_KEYS.get(k)
        lab = f'<a class="gl" href="{h(rel(here, "about.html#g-" + g))}">{h(B.spec_label(k))}</a>' if g else h(B.spec_label(k))
        rows.append(f'<tr><th scope="row">{lab}</th><td data-label="{h(na)}">{H.claim(sa.get(k))}</td><td data-label="{h(nb)}">{H.claim(sb.get(k))}</td><td data-label="Compared">{st}</td></tr>')
    b_ = [f"<h1>{h(na)} vs {h(nb)}</h1>",
          f'<p class="lede">{len(p["shared"])} specs are printed for both machines; {len(p["diff"])} of them differ '
          f'({h(", ".join(B.spec_label(k) for k in p["diff"]))}). Every value below is quoted from its source; open “quote” to see it.</p>',
          f'<p>{_why(H, here, p)}</p>',
          '<ul class="plain">' + "".join(f'<li>{"" if n == _mname(H, x) else h(n) + ": "}{H.a(here, "model", x)} {H.tier_badge(mm)}</li>' for n, x, mm in ((na, a, ma), (nb, b, mb))) + '</ul>',
          '<h2 id="specs">Specs</h2>',
          '<p class="muted">“Same” and “differs” compare the printed values as text. A dash means this wiki page has no value recorded for that field. '
          'Brands and even documents can measure differently, so check the quotes before relying on a difference.</p>',
          f'<div class="table-wrap"><table data-stack><thead><tr><th scope="col">Spec</th><th scope="col">{h(na)}</th><th scope="col">{h(nb)}</th><th scope="col">Compared</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>']
    ga = {g["id"] for g in H.cons_by_model.get(a, [])}
    gb = {g["id"] for g in H.cons_by_model.get(b, [])}
    if ga or gb:
        def lst(ids):
            return ", ".join(f'<a href="{h(rel(here, cons_path(i)))}">{h(cons_title(H.cons_groups[i]))}</a>' for i in sorted(ids)) or '<span class="muted">none</span>'
        b_.append('<h2 id="parts">Bags, belts and filters</h2><p class="muted">By part or store number as listed on each page.</p><ul>'
                  f'<li>Both: {lst(ga & gb)}</li><li>Only {h(na)}: {lst(ga - gb)}</li><li>Only {h(nb)}: {lst(gb - ga)}</li></ul>')
    b_.append('<h2 id="more">More</h2><ul>'
              + (f'<li>Troubleshooting topics: {len(ia)} on the {h(na)} page, {len(ib)} on the {h(nb)} page.</li>' if (ia or ib) else '')
              +               f'<li><a href="{h(rel(here, "compare.html"))}?a={h(a)}&amp;b={h(b)}">Open these two in the interactive comparison</a> to swap in other models.</li>'
              f'<li><a href="{h(rel(here, "compare/index.html"))}">All side-by-side comparisons</a></li></ul>')
    H.write(here, f"{na} vs {nb}", "".join(b_),
            [("index.html", "Home"), ("compare/index.html", "Comparisons"), (None, f"{na} vs {nb}")],
            desc=f"Sourced specs of {na} and {nb} side by side: {len(p['diff'])} of {len(p['shared'])} shared specs differ.")


def compare_index(H):
    here = "compare/index.html"
    by = collections.defaultdict(list)
    for p in H.compare_pairs:
        by[B.brand_name(H.wiki["models"][p["a"]].get("brand"))].append(p)
    toc = " · ".join(f'<a href="#{slug(k)}">{h(k)}</a>' for k in sorted(by))
    b_ = ["<h1>Side-by-side comparisons</h1>",
          f'<p class="lede">{len(H.compare_pairs)} pairs of closely related machines, with every sourced spec next to each other and the differences marked. '
          f'For any other two models, use the <a href="{h(rel(here, "compare.html"))}">interactive comparison</a>.</p>',
          '<p class="muted">How pairs are chosen: two models are paired when they share a family page (or, for pages without a family, the same brand, type and '
          f'model-number prefix), at least three specs are printed for both, and at least one of those differs. Each model appears in at most {CMP_MAX_PER_MODEL} pairs, '
          'preferring the pairs with the most specs in common.</p>',
          f'<p class="toc">{toc}</p>']
    for k in sorted(by):
        b_.append(f'<h2 id="{slug(k)}">{h(k)}</h2><ul>')
        for p in sorted(by[k], key=lambda p: (_short(H, p["a"]), _short(H, p["b"]))):
            b_.append(f'<li><a href="{h(rel(here, cmp_path(p["a"], p["b"])))}">{h(_short(H, p["a"]))} vs {h(_short(H, p["b"]))}</a> '
                      f'<span class="muted">{len(p["diff"])} of {len(p["shared"])} shared specs differ</span></li>')
        b_.append("</ul>")
    H.write(here, "Side-by-side comparisons", "".join(b_), [("index.html", "Home"), (None, "Comparisons")],
            desc=f"{len(H.compare_pairs)} side-by-side comparisons of closely related vacuum models, with sourced specs and the differences marked.")


def _flags(H, m):
    specs, cons, parts, issues = H._eff(m)
    specs = specs or {}
    la = {str(x.get("label", "")).lower(): str(x.get("value", "")).lower() for x in (m.get("listed_attributes") or []) if isinstance(x, dict)}
    power = ""
    if la.get("cordless vs corded") in ("cordless", "corded"):
        power = la["cordless vs corded"]
    elif any(_sv(specs.get(k)) for k in ("battery", "runtime_min")):
        power = "cordless"
    elif _sv(specs.get("cord_length_ft")):
        power = "corded"
    bag = ""
    if _sv(specs.get("bag_capacity")) or any((c.get("kind") == "bag" or c.get("bag_type")) for c in cons):
        bag = "bag"
    elif _sv(specs.get("dust_cup_capacity")):
        bag = "bagless"
    return power, bag


def find_page(H):
    here = "find.html"
    W = H.wiki
    data = []
    for m in sorted(W["models"].values(), key=lambda x: (B.brand_name(x.get("brand")), x.get("name") or "")):
        pw, bg = _flags(H, m)
        data.append({"i": m["id"], "n": _mname(H, m["id"]), "b": m.get("brand") or "", "t": m.get("type") or "", "p": pw, "g": bg,
                     "c": 1 if m.get("tier") == "B" else 0, "u": B.page_path("model", m["id"]), "mn": cval(m.get("model_number")) or ""})
    types = collections.Counter(d["t"] for d in data)
    tl = {t: B.type_label(t) for t in types}
    bl = {d["b"]: B.brand_name(d["b"]) for d in data}
    retrieved = sorted({(m.get("auto") or {}).get("retrieved") for m in W["models"].values() if (m.get("auto") or {}).get("retrieved")})
    when = retrieved[-1] if retrieved else ""
    b_ = ["<h1>Identify a machine</h1>",
          '<p class="lede">Filters model pages by machine type, maker and power source. The model number on the rating plate is the most reliable identifier '
          f'(usually under the machine, on the back, or behind the bag door) and can be looked up with <a href="{h(rel(here, "search.html"))}">search</a>.</p>',
          '<form id="fz" class="finder" onsubmit="return false">',
          '<fieldset><legend>1. What kind of machine?</legend><div id="f-type" class="chips"></div></fieldset>',
          '<fieldset><legend>2. Brand</legend><div id="f-brand" class="chips"></div></fieldset>',
          '<fieldset><legend>3. Anything else you know?</legend>'
          '<p><label>Power <select id="f-pow"><option value="">any</option><option value="corded">corded</option><option value="cordless">cordless (battery)</option></select></label> '
          '<label>Dirt goes into <select id="f-bag"><option value="">either</option><option value="bag">a bag</option><option value="bagless">a bin / dust cup</option></select></label> '
          f'<label>Age <select id="f-age"><option value="">any</option><option value="1">in the maker\'s online catalogue ({h(when)})</option><option value="0">documented from manuals and other sources</option></select></label></p>'
          '<p><label>Part of the model number <input id="f-mn" type="text" autocomplete="off" placeholder="e.g. 116 or UH30"></label> '
          '<button type="button" id="f-reset">Start over</button></p></fieldset></form>',
          '<p id="f-count" class="muted" aria-live="polite"></p><ul id="f-out" class="finder-out"><li>Choose a type or brand above.</li></ul>',
          '<details><summary>What these filters can and cannot tell</summary><ul>'
          '<li>Model years are not recorded on the pages yet, so the "Age" filter only separates machines found in a maker\'s current online catalogue from '
          'those documented from manuals and other sources (which may be current or decades old).</li>'
          '<li>Power and bag filters only match pages whose source states it (a battery or cord spec, a bag or dust-cup capacity, or a bag listed as a consumable). '
          'Pages without that information are left out when those filters are set.</li>'
          f'<li>{len(W["known"])} further model numbers are known but have no page yet; search finds those too.</li></ul></details>',
          data_script(H, "find-data.js", "FZ", {"m": data, "tl": tl, "bl": bl}),
          """<script>(function(){var S={t:'',b:''},$=function(i){return document.getElementById(i);};
var P=new URLSearchParams(location.search);S.t=P.get('type')||'';S.b=P.get('brand')||'';['pow','bag','age','mn'].forEach(function(k){if(P.get(k))$('f-'+k).value=P.get(k);});
function e(s){return String(s).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function cp(s){return String(s||'').toLowerCase().replace(/[^a-z0-9]/g,'');}
function base(skip){var pw=$('f-pow').value,bg=$('f-bag').value,ag=$('f-age').value,mn=cp($('f-mn').value);
return FZ.m.filter(function(d){return (skip==='t'||!S.t||d.t===S.t)&&(skip==='b'||!S.b||d.b===S.b)&&(!pw||d.p===pw)&&(!bg||d.g===bg)&&(ag===''||String(d.c)===ag)&&(!mn||cp(d.mn).indexOf(mn)>=0||cp(d.n).indexOf(mn)>=0);});}
function chips(el,key,lab,list){var c={};list.forEach(function(d){c[d[key]]=(c[d[key]]||0)+1;});var ks=Object.keys(c).filter(Boolean).sort(function(x,y){return c[y]-c[x]||lab[x].localeCompare(lab[y]);});
var cur=S[key];var h='<button type="button" data-v="" aria-pressed="'+(!cur)+'">any</button>';
ks.forEach(function(k){h+='<button type="button" data-v="'+e(k)+'" aria-pressed="'+(cur===k)+'">'+e(lab[k]||k)+' <span class="n">'+c[k]+'</span></button>';});
if(cur&&!c[cur])h+='<button type="button" data-v="'+e(cur)+'" aria-pressed="true">'+e(lab[cur]||cur)+' <span class="n">0</span></button>';$(el).innerHTML=h;}
function r(){chips('f-type','t',FZ.tl,base('t'));chips('f-brand','b',FZ.bl,base('b'));var L=base('');
$('f-count').textContent=L.length+' model page'+(L.length===1?'':'s')+' match'+(L.length===1?'es':'')+(L.length>200?'; showing the first 200. Add a brand or part of the model number.':'.');
$('f-out').innerHTML=L.slice(0,200).map(function(d){return '<li><a href="'+e(d.u)+'">'+e(d.n)+'</a> <span class="muted">'+e(FZ.tl[d.t]||'')+(d.c?' · auto-extracted':'')+'</span></li>';}).join('')||'<li>No pages match these filters. Remove a filter, or <a href="search.html">search by model number</a>.</li>';
var q=new URLSearchParams();if(S.t)q.set('type',S.t);if(S.b)q.set('brand',S.b);['pow','bag','age','mn'].forEach(function(k){if($('f-'+k).value)q.set(k,$('f-'+k).value);});history.replaceState(null,'',q.toString()?'?'+q:location.pathname);}
function clk(key){return function(ev){var t=ev.target.closest('button');if(!t)return;S[key]=t.getAttribute('data-v');r();};}
$('f-type').addEventListener('click',clk('t'));$('f-brand').addEventListener('click',clk('b'));
['f-pow','f-bag','f-age'].forEach(function(i){$(i).addEventListener('change',r);});$('f-mn').addEventListener('input',r);
$('f-reset').addEventListener('click',function(){S.t='';S.b='';['pow','bag','age','mn'].forEach(function(k){$('f-'+k).value='';});r();});r();})();</script>""",
          '<noscript><p>This finder needs JavaScript. Browse <a href="categories/index.html">by type</a> or <a href="brands/index.html">by brand</a> instead.</p></noscript>']
    H.write(here, "Identify a machine", "".join(b_), [("index.html", "Home"), (None, "Identify a machine")],
            desc="Find a vacuum's page by type, brand, power, bag or bagless and model number fragment.")


# ------------------------------------------------------------------ step 3: how-to and troubleshooting hubs, glossary
MAINT_TOPICS = [  # (slug, title, regex on the task name) – first match wins; rule printed on the hub
    ("belts", "Belts", r"belt"),
    ("bags", "Bags", r"\bbag\b|filterbag|dust bag"),
    ("filters", "Filters", r"filter"),
    ("brushes", "Brushes, brush rolls and seals", r"brush|thread lifter|sealing strip|soft roller"),
    ("dust-cups", "Dust cups and bins", r"dust cup|dirt cup|canister|container|bin\b"),
    ("clogs", "Clogs and blockages", r"clog|blockage"),
    ("wet-cleaning", "Tanks, pads and squeegees (wet cleaning)", r"tank|squeegee|pad|water|boiler|formula|depressur|drain|rinse|after-cleaning"),
    ("robots-batteries", "Sensors, contacts and batteries", r"sensor|contact|battery|charge"),
    ("other-maintenance", "Other maintenance", r"."),
]
TROUBLE_TOPICS = [
    ("cord-rewind", "Cord won't rewind", r"cord"),
    ("robot-errors", "Robot stuck, won't dock, or shows an error", r"robot|cliff|dock|side brush|dust-bin|sensor|wheel|error"),
    ("brushroll-not-spinning", "Brush roll won't spin", r"brush ?roll|powermate|powerbrush|brush"),
    ("indicator-lights", "Indicator and warning lights", r"indicator|light"),
    ("wet-cleaning-problems", "Spray, steam, heat and streaking problems", r"spray|solution|steam|heat|water|leak|streak|cloudy"),
    ("shuts-off", "Shuts off during use", r"shut|turns off|stops|cuts out"),
    ("weak-suction", "Weak suction, poor pick-up, hard to push", r"suction|pick|rug|push|weak|vacuum\b"),
    ("wont-start", "Won't start", r"start|turn on|no power|power|\brun"),
    ("other-problems", "Other problems", r"."),
]
GUIDE_WORDS = {  # extra search words for guide pages (search only; not shown on the page)
    "brushroll-not-spinning": "brushroll not spinning spin turning stopped agitator beater bar",
    "cord-rewind": "cord rewind not retracting",
    "wont-start": "won't start not starting no power dead",
    "weak-suction": "weak suction losing suction poor pickup",
    "shuts-off": "shuts off cuts out stops overheating",
}


def rule_words(rx: str) -> str:
    """Plain search words from a topic rule: 'brush ?roll|\\brun' -> 'brush roll brushroll run'."""
    out = []
    for alt in rx.split("|"):
        alt = re.sub(r"\\b|[\^$()]", "", alt)
        if alt in (".", ""):
            continue
        if " ?" in alt:
            out += [alt.replace(" ?", " "), alt.replace(" ?", "")]
        else:
            out.append(alt.replace("?", "").replace("\\", ""))
    return " ".join(out)


CAUSE_GROUPS = [  # (label, regex on the cause text) for the "causes listed most often" counts
    ("Overheat / thermal protector tripped", r"thermal|overheat|thermostat|overload"),
    ("Power supply (plug, outlet, breaker, fuse)", r"plug|outlet|breaker|fuse|no power"),
    ("Battery flat, not seated or not charging", r"battery|charg"),
    ("Blockage or clog in the airflow", r"block|clog|object in|obstruct"),
    ("Full bag, bin, cup or tank", r"full|bag pores"),
    ("Dirty or clogged filters", r"filter"),
    ("Belt worn, broken or off", r"belt"),
    ("Brush roll jammed or wrapped", r"brush|roller"),
    ("Hose split or not connected", r"hose|split"),
    ("Dirty or jammed cord", r"cord"),
    ("Sensors or contacts dirty", r"sensor|contact"),
    ("Settings (height, suction level, mode)", r"height|setting|too strong|mode"),
]


def _topic(rules, text):
    for sl, title, rx in rules:
        if re.search(rx, text or "", re.I):
            return sl
    return rules[-1][0]


def guide_path(sl):
    return f"guides/{sl}.html"


def _docs(H):
    """(doc, kind) for every model and family page, using each page's own entries (inherited ones live on the family)."""
    W = H.wiki
    out = [(m, "model") for m in W["models"].values()] + [(f, "family") for f in W["families"].values()]
    return sorted(out, key=lambda x: (B.brand_name(x[0].get("brand")), x[0].get("name") or x[0]["id"]))


def prepare_guides(H):
    H.maint_by_topic = collections.defaultdict(list)
    H.trouble_by_topic = collections.defaultdict(list)
    for d, kind in _docs(H):
        for t in B.nonempty_list(d.get("maintenance")) or []:
            H.maint_by_topic[_topic(MAINT_TOPICS, t.get("task"))].append((d, kind, t))
        for i in B.nonempty_list(d.get("issues")) or []:
            H.trouble_by_topic[_topic(TROUBLE_TOPICS, i.get("symptom"))].append((d, kind, i))


def _pg(H, here, d, kind):
    return H.a(here, kind, d["id"])


def maint_topic_page(H, sl, title):
    here = guide_path(sl)
    rows = H.maint_by_topic[sl]
    pages = {(k, d["id"]) for d, k, t in rows}
    steps_all = [str(s).lower() for d, k, t in rows for s in (t.get("steps") or [])]
    first = [str((t.get("steps") or [""])[0]).lower() for d, k, t in rows if t.get("steps")]
    n_unplug = sum(1 for s in first if re.search(r"unplug|switch(ed)? off|turn(ed)? off|power off|disconnect", s))
    n_int = sum(1 for d, k, t in rows if t.get("interval"))
    tasks = collections.Counter(t.get("task") for d, k, t in rows)
    b_ = [f"<h1>{h(title)}</h1>",
          f'<p class="lede">{len(rows)} maintenance entries from {len(pages)} model and family pages. '
          'Find your machine and check the cited instructions before starting. Steps and parts vary by model.</p>',
          '<h2 id="common">Common ground</h2><ul>',
          f'<li>{n_unplug} of {len(first)} instructions start by unplugging or switching the machine off (counted from the first step of each).</li>',
          f'<li>{n_int} entries specify a replacement or cleaning interval.</li>',
          '<li>Most named tasks: ' + h("; ".join(f"{k} ({v})" for k, v in tasks.most_common(6))) + '.</li></ul>']
    if sl in ("belts", "bags", "filters"):
        b_.append(f'<p>See also: <a href="{h(rel(here, "consumables/index.html"))}">Bags, belts and filters by part number</a>, with the models each part fits.</p>')
    b_.append('<h2 id="by-model">By model</h2><div class="table-wrap"><table data-stack><thead><tr><th scope="col">Page</th><th scope="col">Task</th><th scope="col">Steps (our summary)</th><th scope="col">Source</th></tr></thead><tbody>')
    for d, k, t in rows:
        steps = "".join(f"<li>{h(s)}</li>" for s in t.get("steps") or [] if not str(s).startswith("Summary in our words"))
        iv = f'<div class="interval"><strong>When:</strong> {H.claim(t.get("interval"))}</div>' if t.get("interval") else ""
        parts = ", ".join(h(x) for x in t.get("parts_needed") or [])
        parts = f'<p class="muted">Parts: {parts}</p>' if parts else ""
        b_.append(f'<tr><td data-label="Page">{_pg(H, here, d, k)}{" <span class=\"muted\">(family)</span>" if k == "family" else ""}</td><td data-label="Task">{h(t.get("task"))}{iv}{parts}</td>'
                  f'<td data-label="Steps"><ol class="steps">{steps}</ol></td><td data-label="Source">{H.ref_list(t.get("refs")) or "—"}</td></tr>')
    b_.append("</tbody></table></div>")
    b_.append(f'<p class="muted">Grouping rule: instructions are filed under “{h(title)}” by keywords in the task name (see the <a href="{h(rel(here, "guides/index.html#rules"))}">hub</a>). '
              'Family entries apply to every model on that family page.</p>')
    H.write(here, f"{title} | Maintenance guides", "".join(b_),
            [("index.html", "Home"), ("guides/index.html", "How-to and troubleshooting"), (None, title)],
            desc=f"{len(rows)} maintenance entries for {title.lower()} across {len(pages)} model and family pages, with sources.")


def _cause_counts(rows):
    c = collections.Counter()
    # Keep each fix with the model, cautions and references it belongs to.
    examples = collections.defaultdict(dict)
    page_counts = collections.Counter()
    anchors = []
    for d, k, i in rows:
        page = (k, d["id"])
        page_counts[page] += 1
        anchor = f'issue-{k}-{d["id"]}-{page_counts[page]}'
        anchors.append(anchor)
        seen = set()
        for x in i.get("causes") or []:
            for lab, rx in CAUSE_GROUPS:
                if re.search(rx, x.get("cause") or "", re.I):
                    if lab not in seen:
                        c[lab] += 1
                        seen.add(lab)
                    if len(examples[lab]) < 3 and (x.get("fix") or "").strip():
                        label = (d.get("name") or d["id"]) + (" (family)" if k == "family" else "")
                        examples[lab].setdefault(page, (anchor, label))
                    break
    return c, examples, anchors


def trouble_topic_page(H, sl, title):
    here = guide_path(sl)
    rows = H.trouble_by_topic[sl]
    pages = {(k, d["id"]) for d, k, i in rows}
    c, examples, anchors = _cause_counts(rows)
    b_ = [f"<h1>{h(title)} — causes and fixes</h1>",
          f'<p class="lede">{len(rows)} troubleshooting entries from {len(pages)} model and family pages. '
          'Check the source for your model. Unplug the machine before checking anything inside it.</p>']
    if c:
        b_.append('<h2 id="causes">Causes listed most often</h2><div class="table-wrap"><table><thead><tr><th scope="col">Cause (our grouping)</th>'
                  '<th scope="col">Entries listing it</th><th scope="col">Examples by model or family</th></tr></thead><tbody>')
        for lab, n in c.most_common():
            links = [f'<a href="#{h(anchor)}">{h(label)}</a>' for anchor, label in examples[lab].values()]
            b_.append(f'<tr><td>{h(lab)}</td><td>{n} of {len(rows)}</td><td>{" · ".join(links) or "—"}</td></tr>')
        b_.append("</tbody></table></div>")
    b_.append('<h2 id="by-model">By model</h2><div class="table-wrap"><table data-stack><thead><tr><th scope="col">Page</th><th scope="col">Symptom</th><th scope="col">Causes and fixes (our summary)</th><th scope="col">Source</th></tr></thead><tbody>')
    for anchor, (d, k, i) in zip(anchors, rows):
        cs = "".join(f'<li>{h(x.get("cause"))}{": " + h(x.get("fix")) if x.get("fix") else ""}</li>' for x in i.get("causes") or [])
        note = f'<p>{h(i["notes"])}</p>' if i.get("notes") else ""
        b_.append(f'<tr id="{h(anchor)}"><td data-label="Page">{_pg(H, here, d, k)}{" <span class=\"muted\">(family)</span>" if k == "family" else ""}</td><td data-label="Symptom">{h(i.get("symptom"))}</td>'
                  f'<td data-label="Causes"><ul>{cs or "<li>—</li>"}</ul>{note}</td><td data-label="Source">{H.ref_list(i.get("refs")) or "—"}</td></tr>')
    b_.append("</tbody></table></div>")
    b_.append(f'<p class="muted">The <a href="{h(rel(here, "guides/index.html#rules"))}">grouping rules</a> count each entry once per cause group. '
              'These counts measure mentions in the sources. They cannot tell you how often a fault occurs.</p>')
    H.write(here, f"{title} | Troubleshooting", "".join(b_),
            [("index.html", "Home"), ("guides/index.html", "How-to and troubleshooting"), (None, title)],
            desc=f"{title} — {len(rows)} troubleshooting entries from {len(pages)} model and family pages, with sources.")


def guides_index(H):
    here = "guides/index.html"
    nm = sum(len(v) for v in H.maint_by_topic.values())
    nt = sum(len(v) for v in H.trouble_by_topic.values())
    b_ = ["<h1>How-to and troubleshooting</h1>",
          f'<p class="lede">Browse {nt} troubleshooting entries and {nm} maintenance entries by topic. '
          'Sources include manuals, manufacturer websites and safety notices. Check the reference for your model.</p>',
          '<h2 id="trouble">Troubleshooting</h2><ul class="hub">']
    disp = ["wont-start", "shuts-off", "weak-suction", "brushroll-not-spinning", "cord-rewind", "indicator-lights", "robot-errors", "wet-cleaning-problems", "other-problems"]
    for sl, title, rx in sorted(TROUBLE_TOPICS, key=lambda t: disp.index(t[0]) if t[0] in disp else 99):
        rows = H.trouble_by_topic.get(sl)
        if rows:
            b_.append(f'<li><a href="{h(rel(here, guide_path(sl)))}">{h(title)}</a> <span class="count">{len(rows)}</span></li>')
    b_.append('</ul><h2 id="maintenance">Maintenance</h2><ul class="hub">')
    for sl, title, rx in MAINT_TOPICS:
        rows = H.maint_by_topic.get(sl)
        if rows:
            b_.append(f'<li><a href="{h(rel(here, guide_path(sl)))}">{h(title)}</a> <span class="count">{len(rows)}</span></li>')
    b_.append(f'</ul><p>Also useful: <a href="{h(rel(here, "consumables/index.html"))}">bags, belts and filters by part number</a>, '
              f'<a href="{h(rel(here, "recalls.html"))}">safety recalls</a>, and the <a href="{h(rel(here, "glossary.html"))}">glossary</a>.</p>')
    b_.append('<h2 id="rules">How entries are grouped</h2><p class="muted">Each entry goes under the first topic whose keywords appear in its task name or symptom '
              '(checked in the order listed below, which is not the display order above), so every entry appears exactly once. Keywords, matched anywhere in the text:</p><ul class="muted">')
    for sl, title, rx in TROUBLE_TOPICS[:-1] + MAINT_TOPICS[:-1]:
        kws = [k.replace("\\b", "").replace(" ?", "").strip() for k in rx.split("|")]
        b_.append(f'<li>{h(title)}: ' + ", ".join(f"“{h(k)}”" for k in kws) + '</li>')
    b_.append("</ul>")
    H.write(here, "How-to and troubleshooting", "".join(b_), [("index.html", "Home"), (None, "How-to and troubleshooting")],
            desc=f"Explore {nt} troubleshooting entries and {nm} maintenance entries by topic, with sources for each model or family.")


GLOSSARY = [  # editorial definitions in our words (not sourced claims); terms used on part, guide and fitting pages
    ("Bag type code", "A letter or name a maker gives to a bag shape so owners can buy the right one, for example Miele GN or Kenmore Type Q. The code, not the vacuum's name, decides fit.", "consumables/index.html#bag-types"),
    ("Belt", "A rubber band from the motor shaft to the brush roll that makes the brush spin. Flat and round belts stretch with age; some machines use a toothed (geared) belt that should not slip.", "guides/belts.html"),
    ("Brush roll", "The spinning bristle cylinder in a floor head or upright nozzle (also brushroll, beater bar, agitator). Hair and string wrapped round it are a common cause of a brush that will not turn.", "guides/brushes.html"),
    ("Dust cup / bin", "The clear container a bagless machine collects dirt in. Most need emptying before they reach the max line to keep suction up.", "guides/dust-cups.html"),
    ("Exhaust filter", "The last filter the air passes before it leaves the machine, after the motor. On many machines this is the HEPA or 'microfilter' stage.", "consumables/index.html#roles"),
    ("Pre-motor filter", "A filter between the bag or bin and the motor that protects the motor from dust (also called motor protection or motor safety filter).", "consumables/index.html#roles"),
    ("Foam / felt filter", "Washable or replaceable filter media, usually as a pre-motor stage. Manuals say whether it may be washed and how long to dry it.", "guides/filters.html"),
    ("Thermal protector", "A safety switch that cuts the motor when it overheats, usually because a blockage or full bag starves it of cooling air. Most reset after the machine cools; manuals say how long.", "guides/shuts-off.html"),
    ("Clog / blockage", "Debris stuck in the hose, wand, inlet or nozzle. Manuals usually suggest checking each section in turn.", "guides/clogs.html"),
    ("Rating plate", "The label with the model number, voltage and wattage, usually under the machine, on the back, or behind the bag or bin door. The model number on it is the best search term.", "find.html"),
    ("Power nozzle / power head", "A floor tool with its own motor (or air turbine) that spins a brush. Electric ones connect through the hose and wand.", "fittings.html"),
    ("Hose cuff / wand end", "The ends of the hose and wand that join to the machine and tools. Their diameter and connector style decide whether parts from another model fit.", "adapters.html"),
    ("Friction fit / taper", "A joint held only by a slightly tapered tube pushed into another. Common on older and universal tools, often around 32 mm or 1 1/4 inch.", "adapters.html"),
    ("Click-in / latch connector", "A joint with a button or latch that locks two parts together. Often brand-specific, so tools rarely move between brands without an adapter.", "fittings.html"),
    ("Squeegee", "The rubber blade on a scrubber or wet cleaner that gathers dirty water so the machine can suck it up.", "guides/wet-cleaning.html"),
    ("Solution and recovery tanks", "On carpet cleaners and scrubbers, the clean-water tank and the dirty-water tank.", "guides/wet-cleaning.html"),
    ("Cliff sensor", "A downward-facing sensor that stops a robot driving off a step. Dirty sensors and dark rugs can trigger errors.", "guides/robot-errors.html"),
    ("OEM part", "A part sold by the machine's own maker. The wiki labels a maker’s store number separately when we have no published part number.", "consumables/index.html"),
    ("Tier (A / B / C)", "How much checking a page has had: A quote-checked against manufacturer documents, B auto-extracted from the maker's site, C a known model number with no page.", "methodology.html#tiers"),
]


def category_extras(H, here, cat, models) -> str:
    """'For this type' box on a category page: finder link, troubleshooting topics and parts drawn from this type's pages."""
    if not hasattr(H, "trouble_by_topic"):
        prepare_guides(H)
    ids = {m["id"] for m in models}
    fams = {m.get("family") for m in models if m.get("family")}
    def mine(d, k):
        return (k == "model" and d["id"] in ids) or (k == "family" and d["id"] in fams)
    tr = collections.Counter()
    for sl, rows in H.trouble_by_topic.items():
        tr[sl] = sum(1 for d, k, i in rows if mine(d, k))
    names = {sl: t for sl, t, r in TROUBLE_TOPICS}
    bits = [f'<a href="{h(rel(here, "find.html"))}?type={h(cat)}">Narrow these down by brand, power and bag</a>']
    top = [(sl, n) for sl, n in tr.most_common(4) if n]
    if top:
        bits.append("Top troubleshooting topics · " + ", ".join(f'<a href="{h(rel(here, guide_path(sl)))}">{h(names[sl])}</a> ({n})' for sl, n in top))
    ncons = len({g["id"] for mid in ids for g in H.cons_by_model.get(mid, [])})
    if ncons:
        bits.append(f'<a href="{h(rel(here, "consumables/index.html"))}">Bags, belts and filters</a>: {ncons} part numbers listed on these pages')
    ncmp = sum(1 for p in getattr(H, "compare_pairs", []) if p["a"] in ids)
    if ncmp:
        bits.append(f'<a href="{h(rel(here, "compare/index.html"))}">{ncmp} side-by-side comparisons</a>')
    return '<aside class="card type-extras"><ul class="plain">' + "".join(f"<li>{x}</li>" for x in bits) + "</ul></aside>"


def glossary_page(H):
    here = "glossary.html"
    terms = sorted(GLOSSARY, key=lambda x: x[0].lower())
    letters = sorted({t[0][0].upper() for t in terms})
    b_ = ["<h1>Glossary</h1>",
          '<p class="lede">Plain-English meanings of the words used on part, how-to and fitting pages. Spec terms such as air watts, water lift and dust class '
          f'are explained in the <a href="{h(rel(here, "about.html#spec-terms"))}">spec glossary</a> on the About page.</p>',
          '<p class="toc">' + " · ".join(f'<a href="#l-{l.lower()}">{l}</a>' for l in letters) + "</p>"]
    cur = None
    for term, d, link in terms:
        l = term[0].upper()
        if l != cur:
            if cur:
                b_.append("</dl>")
            b_.append(f'<h2 id="l-{l.lower()}">{l}</h2><dl class="glossary">')
            cur = l
        b_.append(f'<dt id="t-{slug(term)}">{h(term)}</dt><dd>{h(d)} <a href="{h(rel(here, link))}">See where it is used</a>.</dd>')
    b_.append('</dl><p class="muted">Definitions are editorial explanations in our words, not sourced claims about any particular machine.</p>')
    H.write(here, "Glossary", "".join(b_), [("index.html", "Home"), (None, "Glossary")],
            desc="Plain-English glossary of vacuum parts and maintenance terms: bag type codes, filters, brush rolls, thermal protectors, hose connectors.")


# ------------------------------------------------------------------ step 4: adapter compatibility matrix
CONNECTOR_SYSTEMS = [  # (value, label, editorial explanation in our words)
    ("32mm", "32 mm", "A common European size for wands and tools (roughly 1 1/4 in). Many universal tools are sold in this size."),
    ("35mm", "35 mm", "A slightly larger metric size used on some canisters and wet/dry machines."),
    ("1-1/4in", "1-1/4 in", "The small shop-vac and utility-hose size in North America; close to, but not the same as, 32 mm."),
    ("1-3/8in", "1-3/8 in", "A central-vacuum hose inside diameter."),
    ("1-1/2in", "1-1/2 in", "A size used on some central-vac and commercial tools."),
    ("1-7/8in", "1-7/8 in", "The mid shop-vac hose size."),
    ("2in", "2 in", "Central-vacuum in-wall tubing."),
    ("2-1/2in", "2-1/2 in", "The large shop-vac hose size."),
    ("miele", "Miele system", "Miele's own canister hose, wand and tool ends."),
    ("sebo", "SEBO system", "SEBO's own hose, wand and tool ends."),
    ("kenmore", "Kenmore system", "Kenmore canister wand and tool ends."),
    ("dyson_click", "Dyson click-in", "Dyson's latch-type tool connector on cordless sticks."),
    ("central_cuff", "Central-vac hose cuff", "The hose end that plugs into a central-vacuum wall inlet."),
]
ROLE_LABEL = {"hose_to_machine": "Hose to machine", "hose_to_wand": "Hose to wand", "wand_to_wand": "Wand to wand", "wand_to_tool": "Wand to tool",
              "power_nozzle": "Power-nozzle connection", "central_inlet": "Central-vac inlet", "tubing": "In-wall tubing", "hose": "Hose (nominal size)", "other": "Other"}
REL_LABEL = {"direct": "fits directly", "loose": "fits loosely", "adapter": "needs an adapter", "no": "does not fit", "unknown": "unknown"}
MEAS_KEYS = ("od_mm", "id_mm", "od_tip_mm", "od_root_mm", "id_mouth_mm", "id_depth_mm", "insertion_mm")


def _measured(f):
    m = f.get("measured") or {}
    return {k: m.get(k) for k in MEAS_KEYS if m.get(k) is not None}


def adapters_page(H):
    here = "adapters.html"
    W = H.wiki
    chart = W.get("chart") or {}
    fits = chart.get("fittings") or []
    rels = {}
    for r in chart.get("relations") or []:
        rels[(r["a"], r["b"])] = r
        rels[(r["b"], r["a"])] = r
    n_meas = sum(1 for f in fits if _measured(f))
    n_oem = sum(1 for f in fits if f.get("status") == "oem_stated")
    b_ = ["<h1>Adapter compatibility</h1>",
          f'<p class="lede">Which hose, wand and tool ends fit each other. {len(fits)} fittings are recorded: {n_oem} have a size stated by the manufacturer and '
          f'{n_meas} have been measured. Anything not established by a manufacturer document or a recorded measurement is shown as <strong>unknown</strong>, '
          'never guessed.</p>',
          '<p class="muted">No adapters are sold or recommended here and there are no shop links. Nominal sizes are what the maker prints; real parts vary by a few tenths of a '
          'millimetre and by taper, so two parts with the same nominal size are not assumed to fit.</p>',
          '<nav class="toc" aria-label="On this page"><a href="#systems">Connector systems</a> <a href="#matrix">Fit matrix</a> <a href="#fittings">Fittings and measurements</a> '
          '<a href="#models">Model notes</a> <a href="#measuring">How measurements are taken</a></nav>']
    # systems
    b_.append('<h2 id="systems">Connector systems</h2><div class="table-wrap"><table><thead><tr><th scope="col">System</th><th scope="col">What it is (our words)</th>'
              '<th scope="col">Fittings recorded</th></tr></thead><tbody>')
    for val, lab, d in CONNECTOR_SYSTEMS:
        fl = [f for f in fits if f.get("connector_system") == val]
        cell = ", ".join(f'<a href="#f-{h(f["id"])}">{h(f["name"])}</a>' for f in fl) or '<span class="muted">none recorded yet</span>'
        b_.append(f'<tr id="sys-{h(slug(val))}"><th scope="row">{h(lab)}</th><td>{h(d)}</td><td>{cell}</td></tr>')
    b_.append("</tbody></table></div>")
    # matrix per role group
    b_.append('<h2 id="matrix">Fit matrix</h2><p>Read across a row: does the row\'s part fit the column\'s part? '
              '<span class="fit unknown">?</span> unknown · <span class="fit direct">fits</span> fits directly · <span class="fit adapter">adapter</span> needs an adapter · '
              '<span class="fit no">no</span> does not fit. Each known cell links its evidence below the table.</p>')
    groups = collections.OrderedDict()
    for f in fits:
        key = "Tool and wand ends" if f.get("role") in ("wand_to_tool", "wand_to_wand", "hose_to_wand", "hose_to_machine", "power_nozzle") else "Hoses and tubing"
        groups.setdefault(key, []).append(f)
    notes = []
    for gname, gl in groups.items():
        b_.append(f'<h3>{h(gname)}</h3><div class="table-wrap"><table class="matrix"><thead><tr><th scope="col">Part (row) / fits part number (column)</th>'
                  + "".join(f'<th scope="col" title="{h(f["name"])}">{n}</th>' for n, f in enumerate(gl, 1)) + "</tr></thead><tbody>")
        for ra, fa in enumerate(gl, 1):
            cells = []
            for fb in gl:
                if fa is fb:
                    cells.append('<td class="fit same">same part</td>')
                    continue
                r = rels.get((fa["id"], fb["id"]))
                rl = (r or {}).get("relation") or "unknown"
                if rl is False:
                    rl = "no"
                if rl == "unknown":
                    ma, mb = _measured(fa), _measured(fb)
                    t = "unknown: no evidence yet" if not (ma and mb) else "unknown: both measured, fit not yet tested"
                    cells.append(f'<td class="fit unknown" title="{h(t)}">?</td>')
                else:
                    if not any(x[2] is r for x in notes):
                        notes.append((fa, fb, r))
                    ni = next(i for i, x in enumerate(notes, 1) if x[2] is r)
                    bas = "" if r.get("basis") in ("measured", "oem_stated") else f' <span class="muted">({h(B.words(r.get("basis")))})</span>'
                    cells.append(f'<td class="fit {h(rl)}"><a href="#n-{ni}">{h(REL_LABEL.get(rl, rl))}</a>{bas}</td>')
            b_.append(f'<tr><th scope="row">{ra}. {h(fa["name"])}</th>{"".join(cells)}</tr>')
        b_.append("</tbody></table></div>")
    if notes:
        b_.append('<ol class="fit-notes">' + "".join(f'<li id="n-{i}">{h(a["name"])} / {h(b["name"])}: {h(REL_LABEL.get(r["relation"], r["relation"]))} '
                  f'({h(B.words(r.get("basis")))}). {h(r.get("notes") or "")}{H.ref_list(r.get("refs"))}</li>' for i, (a, b, r) in enumerate(notes, 1)) + "</ol>")
    else:
        b_.append('<p class="muted">No fit between two different parts is established yet: every off-diagonal cell is unknown until someone measures genuine parts '
                  'or a manufacturer document says they fit.</p>')
    # fittings table
    b_.append('<h2 id="fittings">Fittings and measurements</h2><div class="table-wrap"><table data-stack><thead><tr><th scope="col">Fitting</th><th scope="col">Joint</th>'
              '<th scope="col">System</th><th scope="col">Hold</th><th scope="col">Nominal (maker)</th><th scope="col">Measured</th><th scope="col">Used by</th></tr></thead><tbody>')
    syslab = {v: l for v, l, d in CONNECTOR_SYSTEMS}
    for f in fits:
        m = f.get("measured") or {}
        md = _measured(f)
        if md:
            meas = ", ".join(f"{h(B.words(k).replace(' mm', ''))} {v} mm" for k, v in md.items())
            meas += f'<div class="muted">by {h(m.get("measured_by") or "?")} on {h(m.get("measured_on") or "?")}; {h(m.get("instrument") or "instrument not recorded")}</div>'
        else:
            meas = '<span class="muted">not measured</span>'
        used = ", ".join(H.a(here, "family", u) if u in W["families"] else (H.a(here, "model", u) if u in W["models"] else h(u)) for u in f.get("used_by") or [])
        ct = f.get("connector_type") or "unknown"
        b_.append(f'<tr id="f-{h(f["id"])}"><td data-label="Fitting">{h(f["name"])}</td><td data-label="Joint">{h(ROLE_LABEL.get(f.get("role"), "—"))}</td>'
                  f'<td data-label="System">{h(syslab.get(f.get("connector_system"), "—"))}</td><td data-label="Hold">{h(B.words(ct))}</td>'
                  f'<td data-label="Nominal">{H.claim(f.get("nominal"), empty="not published")}</td><td data-label="Measured">{meas}</td><td data-label="Used by">{used or "—"}</td></tr>')
    b_.append("</tbody></table></div>")
    b_.append(f'<p class="muted">The <a href="{h(rel(here, "fittings.html"))}">fitting chart</a> has the same records with notes and relation details.</p>')
    # model notes
    fitdocs = [(d, k) for d, k in _docs(H) if d.get("fit")]
    if fitdocs:
        b_.append('<h2 id="models">Model notes</h2><ul>')
        for d, k in fitdocs:
            fobj = d["fit"]
            known = [ROLE_LABEL.get(x, x) for x in ("hose_to_machine", "hose_to_wand", "wand_to_tool", "power_nozzle_connection") if fobj.get(x)]
            b_.append(f'<li>{H.a(here, k, d["id"])}: {h("recorded: " + ", ".join(known) if known else "no joint recorded")}. {h(fobj.get("notes") or "")}</li>')
        b_.append("</ul>")
    b_.append('<h2 id="measuring">How measurements are taken</h2><ol>'
              '<li>Only genuine parts are measured, and the part number or model is recorded with the reading.</li>'
              '<li>A digital caliper reads each diameter at least three times, turning the part a third of a turn between readings; the average is recorded to 0.1 mm.</li>'
              '<li>Male ends: outside diameter at the tip and at the end of the insertion length (the difference is the taper). Female ends: inside diameter at the mouth and at the bottom.</li>'
              '<li>Insertion depth and the distance from the end to any latch or button are recorded, with the hold type (friction, button latch, twist lock, thread).</li>'
              '<li>A fit is only marked “fits directly” after two real parts have been pushed together and hold without tape, and the person who tried it is recorded.</li></ol>')
    H.write(here, "Adapter compatibility", "".join(b_), [("index.html", "Home"), ("fittings.html", "Fittings"), (None, "Adapter compatibility")],
            desc="Which vacuum hose, wand and tool ends fit each other: connector systems, a fit matrix with unknowns marked, and caliper measurements when taken.")


def measure_checklist(W) -> str:
    """Markdown checklist for measuring every fitting (written to reports/measure-checklist.md by tools/measure_checklist.py)."""
    chart = W.get("chart") or {}
    fits = chart.get("fittings") or []
    out = ["# Measurement checklist: hose, wand and tool ends", "",
           "Generated from `data/fittings/fitting-chart.yaml` by `python3 tools/measure_checklist.py`. Re-run after adding fittings.", "",
           "## Kit", "", "- Digital caliper, 0.01 mm resolution (zero it before each part)", "- Depth rod of the caliper for socket depth and insertion length",
           "- Phone camera for one photo per part, with the part number visible if printed", "",
           "## Per part", "",
           "1. Note the sample: model or part number, and whether it is genuine OEM. Note where it came from (your own machine, borrowed, bought).",
           "2. Male end: outside diameter at the tip (`od_tip_mm`) and at the end of the insertion length (`od_root_mm`). Three readings each, rotating 120 degrees; record the average to 0.1 mm.",
           "3. Female end: inside diameter at the mouth (`id_mouth_mm`) and at the bottom of the socket (`id_depth_mm`). Three readings each.",
           "4. Insertion length (`insertion_mm`): how far the male end goes in before it stops. Latch position (`latch_from_end_mm`) if there is a button or latch.",
           "5. Hold type: friction_taper, button_latch, twist_lock, threaded or cuff (`connector_type`).",
           "6. Fill `measured_by`, `measured_on` (YYYY-MM-DD), `instrument`, `readings`, `method`, `sample`, `source`, and set `status: measured`.",
           "7. Fit tests: push two real parts together. Record a relation (`direct`, `loose`, `adapter`, `no`) with `basis: measured` only after trying it.", "",
           "## Fittings to measure", ""]
    pri = sorted(fits, key=lambda f: (f.get("status") == "measured", f.get("status") != "unmeasured", f["id"]))
    for f in pri:
        m = f.get("measured") or {}
        done = bool(_measured(f))
        used = ", ".join(f.get("used_by") or []) or "—"
        nom = f.get("nominal") or {}
        nomt = f'{nom.get("v")} {nom.get("unit") or ""} (maker: {nom.get("src")}, {nom.get("loc")})'.strip() if nom else "none published"
        out += [f"### [{'x' if done else ' '}] {f['name']} (`{f['id']}`)", "",
                f"- Joint: {ROLE_LABEL.get(f.get('role'), '—')}; system: {f.get('connector_system') or '—'}; status: {f.get('status')}",
                f"- Nominal: {nomt}", f"- Used by: {used}",
                "- Sample to find: a genuine part from one of the machines above", "",
                "| field | value |", "|---|---|"] + [f"| {k} | {m.get(k) if m.get(k) is not None else ''} |" for k in
                ("od_tip_mm", "od_root_mm", "id_mouth_mm", "id_depth_mm", "insertion_mm", "latch_from_end_mm", "readings", "instrument", "sample", "source", "measured_by", "measured_on")] + [""]
    out += ["## Fit tests worth doing first", "",
            "Cross-brand pairs the chart records as unknown; each needs two genuine parts and a recorded result.", ""]
    rels = [r for r in chart.get("relations") or [] if r.get("relation") == "unknown"]
    for r in rels:
        out.append(f"- [ ] `{r['a']}` with `{r['b']}`")
    out.append("")
    out.append("Paste results into `data/fittings/fitting-chart.yaml` (schema: `fitting.measured` and `fit_relation` in `schema/wiki.schema.yaml`), then run `python3 tools/validate.py` and `python3 site/build.py`.")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ step 5: launch readiness (no external actions)
import os as _os

# WIKI_PUBLIC=1 python3 site/build.py  -> a public-ready build in site/out (indexable, no private banner).
# Default stays the preview build: noindex everywhere, robots.txt Disallow: /. Nothing is deployed by either.
PUBLIC = _os.environ.get("WIKI_PUBLIC") == "1"
PRINT_JS = ("<script>addEventListener('beforeprint',function(){[].forEach.call(document.querySelectorAll('details'),function(d){d.dataset.p=d.open?'1':'';d.open=true;});});"
            "addEventListener('afterprint',function(){[].forEach.call(document.querySelectorAll('details'),function(d){d.open=!!d.dataset.p;});});</script>")


def data_script(H, fname, var, obj):
    """Page data as a separate cacheable root-level file instead of an inline blob (perf budget)."""
    (H.out / fname).write_text(f"var {var}=" + json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    return f'<script src="{fname}"></script>'


def _abs(path):
    base = B.SITE_BASE.rstrip("/")
    if path in ("index.html", ""):
        return base + "/"
    return f"{base}/{path}"


def _jsonld(obj):
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + "</script>"


def finalize_html(H, here, html_s, crumbs=None, draft=False, notfound=False):
    """Canonical URL, honest structured data, print helper; in a PUBLIC build also robots/banner changes."""
    head = []
    if not notfound and not draft:
        head.append(f'<link rel="canonical" href="{h(_abs(here))}">')
    if crumbs and not notfound:
        items = []
        for i, (href, label) in enumerate(crumbs, 1):
            it = {"@type": "ListItem", "position": i, "name": label}
            it["item"] = _abs(href if href else here)
            items.append(it)
        head.append(_jsonld({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": items}))
    if here.startswith("models/") and not notfound:
        m = H.wiki["models"].get(here[len("models/"):-5])
        if m:
            # Product without offers, prices or ratings: the wiki sells nothing and rates nothing
            prod = {"@context": "https://schema.org", "@type": "Product", "name": m.get("name") or m["id"],
                    "brand": {"@type": "Brand", "name": B.brand_name(m.get("brand"))}, "url": _abs(here)}
            mn = cval(m.get("model_number"))
            if mn:
                prod["model"] = mn
                prod["mpn"] = mn
            if m.get("type"):
                prod["category"] = B.type_label(m["type"])
            head.append(_jsonld(prod))
    if here == "index.html":
        head.append(_jsonld({"@context": "https://schema.org", "@type": "WebSite", "name": "Vacuum wiki", "url": _abs("index.html"),
                             "potentialAction": {"@type": "SearchAction", "target": _abs("search.html") + "?q={q}", "query-input": "required name=q"}}))
    if head:
        html_s = html_s.replace("</head>", "\n".join(head) + "\n</head>", 1)
    html_s = html_s.replace("</body>", PRINT_JS + "\n</body>", 1)
    html_s = html_s.replace('<nav class="primary">', '<nav class="primary" aria-label="Site">', 1).replace('<nav class="crumbs">', '<nav class="crumbs" aria-label="Breadcrumb">', 1)
    if PUBLIC:
        keep_noindex = draft or notfound or here.startswith("known/") or thin_page(H, here)
        if not keep_noindex:
            html_s = html_s.replace('<meta name="robots" content="noindex,nofollow">', '<meta name="robots" content="index,follow">', 1)
        elif not (draft or notfound):  # thin pages and known/ lists: keep out of the index, but let crawlers follow the links
            html_s = html_s.replace('<meta name="robots" content="noindex,nofollow">', '<meta name="robots" content="noindex,follow">', 1)
        html_s = re.sub(r'<div class="banner">.*?</div>\n', "", html_s, count=1, flags=re.S)
        html_s = html_s.replace(" · Vacuum wiki (preview)</title>", " · Vacuum wiki</title>", 1)
        html_s = html_s.replace("<small>Preview · sourced YAML</small>", "<small>Sourced from manufacturers</small>", 1)
        html_s = html_s.replace("<p>Preview build compiled from <code>data/</code>.", "<p>Compiled from <code>data/</code>.", 1)
    return html_s


CMP_MIN_SHARED_INDEX = 5   # a compare page is indexable only with this many sourced spec rows in common
CONS_MIN_MODELS_INDEX = 3  # a consumable page is indexable only when this many models list the part


def thin_page(H, here):
    """True for built pages that stay noindex (and out of the sitemap) even in a public build: thin or templated pages.
    Stub model/family pages, model pages without specs, the search page, compare pages with
    fewer than CMP_MIN_SHARED_INDEX shared sourced specs, and consumable pages naming fewer than CONS_MIN_MODELS_INDEX
    models. Known-number lists, drafts and 404 are handled by the caller."""
    if here == "search.html":
        return True
    if here.startswith("models/") or here.startswith("families/"):
        pool = H.wiki["models"] if here.startswith("models/") else H.wiki["families"]
        d = pool.get(here.split("/", 1)[1][:-5])
        if not d:
            return False
        # _eff: family-inherited and auto-extracted (Tier B) specs count, as they do on the page
        return d.get("status") == "stub" or (here.startswith("models/") and not B.has_specs(H._eff(d)[0]))
    if here.startswith("compare/") and "--" in here:
        a, b = here[len("compare/"):-5].split("--", 1)
        p = next((x for x in getattr(H, "compare_pairs", []) if x["a"] == a and x["b"] == b), None)
        return p is None or len(p["shared"]) < CMP_MIN_SHARED_INDEX
    if here.startswith("consumables/") and here != "consumables/index.html":
        g = (getattr(H, "cons_groups", None) or {}).get(here[len("consumables/"):-5])
        return g is not None and g.get("n_models", 0) < CONS_MIN_MODELS_INDEX
    return False


def robots_txt():
    if PUBLIC:
        # /known/ is NOT disallowed: its pages carry noindex,follow, and a crawler must fetch them to see that
        return ("# Vacuum wiki\nUser-agent: *\nAllow: /\nDisallow: /bot.html\nDisallow: /legal.html\nDisallow: /takedown.html\n"
                f"Sitemap: {B.SITE_BASE.rstrip('/')}/sitemap.xml\n")
    return "# Preview build — do not index.\nUser-agent: *\nDisallow: /\n"


def not_found_body():
    return ('<h1>Page not found</h1><p class="lede">That page is not in this wiki. It may have been renamed when model pages were regrouped.</p>'
            '<form action="/search.html" method="get" role="search" class="nf-search"><label for="nfq">Search for it</label> '
            '<input id="nfq" type="search" name="q"> <button type="submit" class="btn">Search</button></form>'
            '<p>Or start from <a href="/index.html">Home</a> · <a href="/find.html">Identify a machine</a> · <a href="/consumables/index.html">Bags, belts and filters</a> · '
            '<a href="/guides/index.html">How-to and troubleshooting</a> · <a href="/brands/index.html">Brands</a> · <a href="/all.html">All pages</a></p>'
            "<script>(function(){var p=location.pathname.split('/').pop().replace(/\\.html?$/,'').replace(/[-_]+/g,' ').trim();"
            "if(p&&p!=='404'){document.getElementById('nfq').value=p;}})();</script>")


def _load_changelog():
    import yaml
    p = posixpath.join(posixpath.dirname(__file__), "changelog.yaml")
    try:
        with open(p, encoding="utf-8") as fh:
            return yaml.safe_load(fh) or []
    except FileNotFoundError:
        return []


def changelog_page(H):
    here = "changelog.html"
    entries = _load_changelog()
    b_ = ["<h1>Changelog</h1>", '<p class="lede">What changed on the site, newest first. Data corrections are listed when they change a published value.</p>']
    for e in entries:
        b_.append(f'<h2 id="v-{h(re.sub(r"[^a-z0-9]+", "-", (str(e["date"]) + "-" + e["title"]).lower()).strip("-"))}">{h(str(e["date"]))}: {h(e["title"])}</h2><ul>' + "".join(f"<li>{h(x)}</li>" for x in e.get("items") or []) + "</ul>")
    H.write(here, "Changelog", "".join(b_), [("index.html", "Home"), ("about.html", "About"), (None, "Changelog")],
            desc="What changed on the vacuum wiki, newest first: new pages, features and data corrections.")


SRC_LABEL = {"mfr_product_page_auto": "Manufacturer product pages (auto-extracted)", "oem_manual": "Owner's manuals", "oem_web": "Manufacturer web pages",
             "encyclopedia_pointer": "Encyclopedia articles (pointers only, for history)", "government": "Government records (mostly CPSC recalls)",
             "oem_spec_sheet": "Manufacturer spec sheets", "company_history": "Company history pages", "press_release": "Press releases",
             "oem_parts_list": "Manufacturer parts lists", "oem_era_retailer_manual": "Retailer-branded owner's manuals (Kenmore)",
             "retailer_listing": "Retailer listings (model numbers and names only)", "review_site": "Review sites (model numbers only)",
             "manual_library": "Manual-library indexes (model names only)"}


def methodology_page(H):
    here = "methodology.html"
    W = H.wiki
    tc = collections.Counter(H.tier(m) for m in W["models"].values())
    st = collections.Counter(m.get("status") for m in W["models"].values())
    nsrc = len(W.get("sources") or {})
    stypes = collections.Counter((s or {}).get("source_type") or (s or {}).get("type") or "other" for s in (W.get("sources") or {}).values())
    nclaims = 0
    def walk(o):
        nonlocal nclaims
        if isinstance(o, dict):
            if B.is_claim(o):
                nclaims += 1
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    for m in list(W["models"].values()) + list(W["families"].values()):
        walk(m)
    b_ = ["<h1>About the data: method, tiers and sources</h1>",
          f'<p class="lede">How the {len(W["models"])} model pages are made, how much each has been checked, and what the numbers on a page do and do not mean. '
          f'There are {nclaims} sourced values on model and family pages, drawn from {nsrc} recorded sources.</p>',
          '<nav class="toc" aria-label="On this page"><a href="#tiers">Tiers</a> <a href="#claims">What a value is</a> <a href="#sources">Sources</a> '
          '<a href="#checks">Checks</a> <a href="#derived">Derived pages</a> <a href="#limits">Limits</a></nav>',
          '<h2 id="tiers">Tiers</h2><div class="table-wrap"><table><thead><tr><th scope="col">Tier</th><th scope="col">Pages</th><th scope="col">What it means</th></tr></thead><tbody>',
          f'<tr><td>A · quote-checked</td><td>{tc.get("A", 0)}</td><td>{h(H.TIER_INFO["A"])}</td></tr>',
          f'<tr><td>B · auto-extracted</td><td>{tc.get("B", 0)}</td><td>{h(H.TIER_INFO["B"])}</td></tr>',
          f'<tr><td>C · known model number</td><td>{len(W["known"])}</td><td>{h(H.TIER_INFO["C"])}</td></tr></tbody></table></div>',
          f'<p>Completeness is separate from tier: {st.get("full", 0)} pages are full, {st.get("partial", 0)} partial and {st.get("stub", 0)} stubs. {h(" ".join(B.STATUS_INFO.values()))}</p>',
          '<h2 id="claims">What a value is</h2><p>Every spec, part number and date on a model page is stored as a claim: the value, the source it came from, the page or '
          'section, a short verbatim quote, and a confidence (high when the maker states it for this exact model, medium for a family or series, low for weak evidence). '
          'Open “quote” next to a value to see the source text. Maintenance and troubleshooting entries cite the material behind each summary or point to the relevant manual section.</p>',
          '<h2 id="sources">Sources</h2><ul>' + "".join(f"<li>{h(SRC_LABEL.get(k, B.words(k)))}: {v}</li>" for k, v in stypes.most_common(10)) + "</ul>"
          '<p class="muted">Manuals and product pages are kept as local reference copies to re-check quotes; they are not republished. Seller and marketplace values are '
          f'kept apart and labelled (see <a href="{h(rel(here, "unverified.html"))}">Unverified values</a>).</p>',
          '<h2 id="checks">Checks before a build</h2><ol><li>Schema: every record matches the published schema.</li>'
          '<li>Provenance: every quote-checked quote is found again in the cached source and contains the value; auto-extracted values carry the page URL, date and extraction method.</li>'
          '<li>Copy limits: quotes are capped at 40 words, and our own summaries are flagged if they repeat 12 or more words in a row from a cited source.</li>'
          '<li>Site check: no broken links or anchors, no orphan pages, one heading per page, a description and breadcrumbs on every page.</li>'
          '<li>Sampling: about 5% of auto-extracted pages per brand (at least 3) are re-fetched and re-checked; a brand over a 2% error rate drops to known-model-number only.</li></ol>',
          '<h2 id="derived">Derived pages</h2><p>Some pages rearrange existing values without adding facts. Each states its rule:</p><ul>'
          f'<li><a href="{h(rel(here, "consumables/index.html"))}">Bags, belts and filters</a>: grouped by the part or store number each page lists. Filter roles come from keywords in the maker\'s part name.</li>'
          f'<li><a href="{h(rel(here, "compare/index.html"))}">Side-by-side comparisons</a>: pairs from the same family (or brand, type and model-number prefix) with at least three specs in common.</li>'
          f'<li><a href="{h(rel(here, "guides/index.html"))}">How-to and troubleshooting</a>: entries filed by keywords in the task or symptom name.</li>'
          f'<li><a href="{h(rel(here, "find.html"))}">Identify a machine</a>: filters on stated type, brand, power and bag data only.</li>'
          f'<li><a href="{h(rel(here, "adapters.html"))}">Adapter compatibility</a>: fit is unknown unless a maker states it or a measurement is recorded.</li></ul>',
          '<h2 id="limits">Limits</h2><ul><li>Model years are not yet recorded on pages.</li><li>Specs measured by different makers are not always comparable.</li>'
          '<li>Absence of a value means no source states it, not that the machine lacks the feature.</li>'
          f'<li>Corrections: see the <a href="{h(rel(here, "changelog.html"))}">changelog</a>.</li></ul>']
    H.write(here, "About the data: method, tiers and sources", "".join(b_), [("index.html", "Home"), ("about.html", "About"), (None, "Method and tiers")],
            desc="How vacuum wiki pages are made: sourced claims with quotes, quote-checked vs auto-extracted tiers, validation checks and derived-page rules.")


def build_pages(H):
    for g in H.cons_groups.values():
        consumable_page(H, g)
    consumables_index(H)
    for p in H.compare_pairs:
        compare_pair_page(H, p)
    compare_index(H)
    find_page(H)
    prepare_guides(H)
    for sl, title, rx in TROUBLE_TOPICS:
        if H.trouble_by_topic.get(sl):
            trouble_topic_page(H, sl, title)
    for sl, title, rx in MAINT_TOPICS:
        if H.maint_by_topic.get(sl):
            maint_topic_page(H, sl, title)
    guides_index(H)
    glossary_page(H)
    adapters_page(H)
    methodology_page(H)
    changelog_page(H)


def search_items(wiki, H):
    items = []
    for g in getattr(H, "cons_groups", {}).values():
        txt = " ".join([g["pn"], norm_pn(g["pn"]), g["brand"], B.brand_name(g["brand"]), g["kind"], " ".join(g["all_names"]), " ".join(g["type_codes"]), " ".join(g["roles"])]).lower()
        items.append({"id": g["id"], "kind": "store number" if g["store"] else "part number", "name": cons_title(g), "brand": B.brand_name(g["brand"]), "href": cons_path(g["id"]), "text": txt, "mn": [norm_pn(g["pn"])]})
    items.append({"id": "consumables", "kind": "page", "name": "Bags, belts and filters", "brand": "", "href": "consumables/index.html",
                  "text": "bags belts filters hepa foam replacement part numbers consumables fits which models tanks lids adapters"})
    items.append({"id": "find", "kind": "page", "name": "Identify a machine", "brand": "", "href": "find.html",
                  "text": "find your vacuum identify which model do i have wizard type brand cordless bagless"})
    items.append({"id": "compare-index", "kind": "page", "name": "Side-by-side comparisons", "brand": "", "href": "compare/index.html",
                  "text": "compare comparison vs versus difference side by side"})
    items.append({"id": "guides", "kind": "page", "name": "How-to and troubleshooting", "brand": "", "href": "guides/index.html",
                  "text": "how to troubleshooting fix repair maintenance problem won't start suction belt filter"})
    items.append({"id": "adapters", "kind": "page", "name": "Adapter compatibility", "brand": "", "href": "adapters.html",
                  "text": "adapter compatibility hose wand tool fit diameter 32mm 35mm 1-1/4 miele sebo kenmore dyson click measure caliper"})
    items.append({"id": "methodology", "kind": "page", "name": "About the data: method, tiers and sources", "brand": "", "href": "methodology.html",
                  "text": "methodology method tiers sources validation how pages are made accuracy"})
    items.append({"id": "changelog", "kind": "page", "name": "Changelog", "brand": "", "href": "changelog.html", "text": "changelog changes updates new corrections"})
    items.append({"id": "glossary", "kind": "page", "name": "Glossary", "brand": "", "href": "glossary.html",
                  "text": "glossary meaning definition terms " + " ".join(t[0] for t in GLOSSARY).lower()})
    for rules, store in ((TROUBLE_TOPICS, "trouble_by_topic"), (MAINT_TOPICS, "maint_by_topic")):
        for sl, title, rx in rules:
            if getattr(H, store, {}).get(sl):
                items.append({"id": "guide-" + sl, "kind": "guide", "name": title, "brand": "", "href": guide_path(sl),
                              "text": (title + " troubleshooting how to fix " + rule_words(rx) + " " + GUIDE_WORDS.get(sl, "")).lower()})
    for p in getattr(H, "compare_pairs", []):
        na, nb = _short(H, p["a"]), _short(H, p["b"])
        items.append({"id": f'{p["a"]}--{p["b"]}', "kind": "comparison", "name": f"{na} vs {nb}", "brand": "", "href": cmp_path(p["a"], p["b"]),
                      "text": f"{na} vs {nb} compare difference".lower()})
    return items


def _mn_values(d):
    out = []
    mn = d.get("model_number")
    if isinstance(mn, dict):
        mn = mn.get("v")
    if isinstance(mn, str):
        out += [x for x in re.split(r"[,/;]| or ", mn) if x.strip()]
    out += [str(x) for x in ((d.get("auto") or {}).get("skus") or [])]
    out += [str(x) for x in (d.get("covered_model_numbers") or []) if isinstance(x, (str, int))]
    out += [str(a.get("v")) for a in (d.get("aliases") or []) if isinstance(a, dict) and a.get("v")]
    return sorted({norm_pn(x) for x in out if norm_pn(x)})


def enrich_search(items, wiki):
    """Add an 'mn' list (punctuation-free model/part numbers) used by search.js for exact-number ranking."""
    pools = {"model": wiki["models"], "model · auto-extracted": wiki["models"], "known model number only": wiki["known"], "family": wiki["families"]}
    for it in items:
        d = pools.get(it["kind"], {}).get(it["id"])
        if d:
            v = _mn_values(d)
            if v:
                it["mn"] = v
        if it["kind"] == "known model number only":
            it["nf"] = 1
    return items


def sitemap_urls(wiki, H=None):
    urls = ["consumables/index.html", "find.html", "compare/index.html", "guides/index.html", "glossary.html", "adapters.html", "methodology.html", "changelog.html"]
    if H is not None:
        urls += [cons_path(g["id"]) for g in sorted(H.cons_groups.values(), key=lambda x: x["id"]) if g["n_models"] >= 1]
        urls += [cmp_path(p["a"], p["b"]) for p in H.compare_pairs]
        urls += [guide_path(sl) for sl, t, r in TROUBLE_TOPICS + MAINT_TOPICS if (H.trouble_by_topic.get(sl) or H.maint_by_topic.get(sl))]
        # sitemap review (step 5): reference sections that were built but never listed
        urls += ["fittings.html"]
        for d in ("history", "tech", "manufacturers", "bags", "chemicals"):
            urls += sorted(p.relative_to(H.out).as_posix() for p in (H.out / d).glob("*.html"))
    return urls
