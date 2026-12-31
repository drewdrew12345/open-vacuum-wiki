#!/usr/bin/env python3
"""Missing-model gap report: which model numbers a brand's own public pages list that data/models does not have yet.

  python3 tools/gap_report.py                    # all brands in tools/gap_sources.yaml (cached pages reused)
  python3 tools/gap_report.py roborock lindhaus  # some brands
  python3 tools/gap_report.py --offline          # cache only: no network request at all (missing pages are reported)
  python3 tools/gap_report.py --refresh          # re-fetch listing pages (product pages stay cached)

Reads data/models (never writes it) and the per-brand source list in tools/gap_sources/. Every page goes through the
polite crawler (tools/crawl.py: identified UA, robots.txt obeyed, >= 3 s per host, cached under cache/crawl/, blocks
never worked around). Writes site/out/model-gaps.json and site/out/model-gaps.md (the site build does this too; the
files are not committed). Re-running with the same cache gives the same report (idempotent). Filling a gap is a
separate, explicit step: tools/add_model.py.

Model numbers are compared by key: letters and digits only, lower case, "+" read as "plus", the brand's own name
dropped (tools/gap_sources/ `brand_words`). A model counts as present when its key equals the key of a page's
model_number, an alias, a variant number, an auto SKU, the model token of the page name, or the
whole page name (brand and any " - CODE" tail dropped).
"""
import os, re, sys, json, glob, html, hashlib, datetime, argparse, urllib.parse, gzip
import xml.etree.ElementTree as ET
import yaml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "site", "out")

# words that end a model token inside a product name ("Roborock S7 MaxV Ultra Robot Vacuum" -> "S7 MaxV Ultra")
STOP = (r"robot(?:ic)?|robotvacuum|vacuum|vacuums|vac|cleaner|cleaners|wet|cordless|corded|stick|handheld|hand|upright|canister|"
        r"with|and|for|self[- ]?empty(?:ing)?|auto[- ]?empty|mop|mopping|carpet|floor|hard|steam|bagless|bagged|lightweight|"
        r"pet|refurbished|bundle|combo(?=\s+(?:kit|set))|series|system|cleaning|scrubber|sweeper|sweeping|extractor|"
        r"powered|professional|commercial|portable|dust|dry|kit|set|vacuum-mop|2-in-1|3-in-1|4-in-1|5-in-1|6-in-1|7-in-1")
STOP_RE = re.compile(r"(?i)(?:^|\s)(?:" + STOP + r")(?=\s|$|[,.:;/)\]-])")
CUT_RE = re.compile(r"\s+[-\u2013\u2014|:&]\s+|\s*[,(\[|]\s*|\s+[-\u2013]$|-trade in.*$|\s+-\s*$")


def key(s, brand_words=()):
    """comparison key: lower case letters/digits, '+' -> 'plus', brand words dropped"""
    s = html.unescape(str(s or "")).replace("\u00ae", "").replace("\u2122", "").lower().replace("+", " plus ")
    for w in sorted(brand_words, key=len, reverse=True):
        s = re.sub(r"(?<![a-z0-9])" + re.escape(w.lower()) + r"(?![a-z0-9])", " ", s)
    return re.sub(r"[^a-z0-9]", "", s)


def model_token(name, brand_words=(), model_re=None, model_strip=None, stop=None):
    """the model part of a product name, as printed (None when nothing model-like is left).
    model_strip: regex removed first (e.g. a category prefix "Backpack vacuum cleaner | "), then leading all-lower-case
    words are dropped ("professional upright vacuum LB3" -> "LB3"); stop: extra brand-specific stop words"""
    n = " ".join(html.unescape(str(name or "")).replace("\u00ae", "").replace("\u2122", "").replace("\u00a0", " ").split())
    if model_strip:
        n = re.sub(model_strip, "", n).strip()
        n = re.sub(r"^(?:[a-z][a-z-]*\s+)+(?=[A-Z0-9])", "", n)
    if model_re:
        m = re.search(model_re, n)
        return " ".join(m.group(1).split()) if m else None
    for w in sorted(brand_words, key=len, reverse=True):
        n = re.sub(r"(?i)(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])", " ", n)
    n = " ".join(n.split())
    n = CUT_RE.split(n, 1)[0]
    m = STOP_RE.search(n)
    if m: n = n[:m.start()]
    if stop:
        m = re.search(r"(?i)(?:^|\s)(?:" + stop + r")(?=\s|$)", n)
        if m: n = n[:m.start()]
    n = n.strip(" -\u2013,.:;/")
    return n if re.search(r"[A-Za-z0-9]", n or "") and len(key(n)) >= 2 else None


def load_conf(root=None):
    import sources
    return sources.load_gap_conf(root or ROOT)


def brand_words(brand, cfg):
    return [brand] + list((cfg or {}).get("brand_words") or [])


def full_name(name, brand_words=()):
    """the whole page name minus the brand and any " - CODE" / "(...)" tail: "Miele Blizzard CX1 Cat & Dog PowerLine" ->
    "Blizzard CX1 Cat & Dog PowerLine" (model_token stops at " & "; trims named "Cat & Dog" need the full name to match)"""
    n = " ".join(html.unescape(str(name or "")).replace("\u00ae", "").replace("\u2122", "").split())
    for w in sorted(brand_words, key=len, reverse=True):
        n = re.sub(r"(?i)(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])", " ", n)
    return re.split(r"\s+[-\u2013\u2014|]\s+|\s*[(\[]", " ".join(n.split()), 1)[0].strip() or None


def have_keys(brand, words):
    """keys of every model page of this brand (all tiers) -> page ids"""
    out = {}
    for fp in sorted(glob.glob(os.path.join(ROOT, "data", "models", brand, "*.yaml"))):
        d = yaml.safe_load(open(fp, encoding="utf-8")) or {}
        if d.get("kind") != "model": continue
        vals = [(d.get("model_number") or {}).get("v")]
        vals += [a.get("v") for a in d.get("aliases") or [] if isinstance(a, dict)]
        vals += [((v or {}).get("number") or {}).get("v") for v in d.get("variants") or [] if isinstance(v, dict)]
        vals += list((d.get("auto") or {}).get("skus") or [])
        vals.append(model_token(d.get("name"), words))
        vals.append(full_name(d.get("name"), words))
        for v in vals:
            k = key(v, words)
            if len(k) >= 2: out.setdefault(k, set()).add(d.get("id"))
    return out


# ---------------------------------------------------------------- fetching (polite crawler, cache first)
class Fetcher:
    def __init__(self, offline=False, refresh=False):
        import crawl
        self.crawl, self.cr, self.offline, self.refresh = crawl, crawl.Crawler(), offline, refresh

    def get(self, url, listing=False):
        """-> (status, body bytes, meta) ; status 'blocked' / 'disallowed' / 'not cached' / 'error: ...' on failure"""
        if self.offline:
            meta, body = self.cr.cached(url)
            return (meta["status"], body, meta) if meta else ("not cached", b"", None)
        try:
            meta, body = self.cr.get(url, fresh=bool(listing and self.refresh))
            return meta["status"], body, meta
        except self.crawl.HostBlocked as e:
            return f"blocked ({e})", b"", None
        except self.crawl.Disallowed as e:
            return "disallowed by robots.txt", b"", None
        except Exception as e:
            return f"error: {str(e)[:120]}", b"", None


def sitemap_locs(F, url, depth=0, seen=None, errors=None):
    """-> [(page_url, sitemap_file_url)] following sitemap indexes"""
    seen = seen if seen is not None else set()
    if url in seen or depth > 3: return []
    seen.add(url)
    st, body, _ = F.get(url, listing=True)
    if st != 200:
        if errors is not None: errors.append({"url": url, "status": str(st)})
        return []
    if body[:2] == b"\x1f\x8b": body = gzip.decompress(body)
    try: root = ET.fromstring(body)
    except ET.ParseError:
        if errors is not None: errors.append({"url": url, "status": "not XML"})
        return []
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    if root.tag.endswith("sitemapindex"):
        out = []
        for loc in root.iter(ns + "loc"):
            u = loc.text.strip()
            out += sitemap_locs(F, u, depth + 1, seen, errors)
        return out
    return [(loc.text.strip(), url) for loc in root.iter(ns + "loc")]


def page_title(body):
    t = body.decode("utf-8", "replace")
    for pat in (r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', r"<title[^>]*>(.*?)</title>", r"<h1[^>]*>(.*?)</h1>"):
        m = re.search(pat, t, re.S | re.I)
        if m:
            s = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", m.group(1))).split())
            if s: return s, ("og:title" if "og:title" in pat else "title" if "<title" in pat else "h1")
    return None, None


def type_guess(text, type_map):
    """(type, subtype, matched words) from the first type_map rule whose regex matches the source's own wording"""
    for rule in type_map or []:
        m = re.search(rule["re"], text or "", re.I)
        if m: return rule["type"], rule.get("subtype"), m.group(0)
    return None, None, None


def collect(brand, cfg, F, log=print):
    """-> (items, source_status). One item per distinct model key found on the brand's configured pages."""
    words = brand_words(brand, cfg)
    items, status = {}, []
    tmap = cfg.get("type_map") or []
    for src in cfg.get("sources") or []:
        kind = src["kind"]; n0 = len(items); errs = []
        excl = re.compile(src["exclude"], re.I) if src.get("exclude") else None
        if kind == "shopify":
            base = src["base"].rstrip("/")
            for p in range(1, 40):
                url = f"{base}/products.json?limit=250&page={p}"
                st, body, meta = F.get(url, listing=True)
                if st != 200: errs.append({"url": url, "status": str(st)}); break
                try: prods = json.loads(body.decode("utf-8", "replace")).get("products") or []
                except Exception: errs.append({"url": url, "status": "not JSON"}); break
                if not prods: break
                for pr in prods:
                    title = " ".join(html.unescape(pr.get("title") or "").split())
                    ptype = pr.get("product_type") or ""
                    if src.get("types") and not re.search(src["types"], f"{ptype} {title}", re.I): continue
                    if src.get("ptypes") and not re.search(src["ptypes"], ptype, re.I): continue
                    if excl and excl.search(f"{title} {pr.get('handle')}"): continue
                    mt = model_token(title, words, src.get("model_re"), src.get("model_strip"), src.get("stop"))
                    if not mt: continue
                    t, stp, tw = type_guess(title, tmap)  # the quote is the title, so only its words count
                    if tw and tw.lower() not in title.lower(): t = stp = tw = None  # type words must be in the quoted title
                    add(items, words, {"model": mt, "name": title, "url": f"{base}/products/{pr.get('handle')}", "source_url": url,
                                       "quote": f"title: {title}", "method": "shopify_json", "loc": f"product {title}"[:120],
                                       "type": t, "subtype": stp, "type_words": tw, "retrieved": (meta or {}).get("retrieved")})
        elif kind in ("sitemap", "pages"):
            locs = []
            for sm in src.get("sitemaps") or [src.get("sitemap")]:
                locs += sitemap_locs(F, sm, errors=errs)
            locs += [(u, None) for u in src.get("urls") or []]
            inc = re.compile(src["include"], re.I) if src.get("include") else None
            seen_u = set()
            for u, smf in locs:
                if u in seen_u: continue
                seen_u.add(u)
                if inc and not inc.search(u): continue
                if excl and excl.search(u): continue
                if kind == "sitemap":
                    m = re.search(src["url_re"], u)
                    if not m: continue
                    mt = m.group(1)
                    if src.get("model_upper"): mt = mt.upper()
                    if key(mt, words) not in key(u, ()):  # the model number must be printed in the URL itself
                        continue
                    t, stp, tw = type_guess(u, tmap)
                    add(items, words, {"model": mt, "name": f"{cfg.get('label', brand)} {mt}", "url": u, "source_url": smf,
                                       "quote": f"<loc>{u}</loc>", "method": "sitemap", "loc": "product URL in sitemap",
                                       "type": t, "subtype": stp, "type_words": tw if tw and tw.lower() in u.lower() else None})
                    continue
                st, body, meta = F.get(u)
                if st != 200: errs.append({"url": u, "status": str(st)}); continue
                title, where = page_title(body)
                if not title: continue
                if src.get("title_strip"): title = re.sub(src["title_strip"], "", title).strip()
                raw_title = title
                if excl and excl.search(title): continue
                if not re.search(r"\s", title): continue  # a bare slug ("roborock-q7-max-advance") is not a printed name
                if src.get("title_require") and not re.search(src["title_require"], title): continue
                mt = model_token(title, words, src.get("model_re"), src.get("model_strip"), src.get("stop"))
                if not mt: continue
                text = body.decode("utf-8", "replace")
                t, stp, tw = type_guess(raw_title, tmap)
                add(items, words, {"model": mt, "name": raw_title if re.search(re.escape(cfg.get("label", brand)), raw_title, re.I) else f"{cfg.get('label', brand)} {raw_title}",
                                   "url": u, "source_url": u, "quote": f"title: {raw_title}", "method": "page_title", "loc": where,
                                   "type": t, "subtype": stp, "type_words": tw, "retrieved": (meta or {}).get("retrieved")})
        else:
            errs.append({"url": None, "status": f"unknown source kind {kind}"})
        status.append({"kind": kind, "where": src.get("base") or src.get("sitemap") or (src.get("sitemaps") or [None])[0] or (src.get("urls") or [None])[0],
                       "models": len(items) - n0, "problems": errs[:20], "problem_count": len(errs)})
        log(f"  {brand}: {kind} {status[-1]['where']}: +{len(items) - n0} models, {len(errs)} problem(s)")
    return list(items.values()), status


def add(items, words, it):
    k = key(it["model"], words)
    if len(k) < 2: return
    it["key"] = k
    if k not in items: items[k] = it


# ---------------------------------------------------------------- third-party family checklists
# A brand without a readable maker catalog (or with one that lists current machines only) can carry a checklist:
# tools/gap_sources/<brand>.yaml `checklist: tools/gap_checklists/<brand>.yaml`, or an inline `families:` list in the same shape.
# Checklist sources are typed (CHECKLIST_KINDS) and tagged current/historic; retailer listings and the like are discovery
# only: they back a Tier C model number and name, never a Tier A/B spec. Read-only here; nothing is fetched.
CHECKLIST_KINDS = {"retailer_listing", "review_site", "manual_library", "parts_diagram", "regulatory", "patent",
                   "encyclopedia", "archive_snapshot", "maker_document"}


def load_checklist(b, cfg):
    fams, srcs, errs = list(cfg.get("families") or []), dict(cfg.get("checklist_sources") or {}), []
    if cfg.get("checklist"):
        fp = os.path.join(ROOT, cfg["checklist"])
        if os.path.exists(fp):
            d = yaml.safe_load(open(fp, encoding="utf-8")) or {}
            fams += d.get("families") or []; srcs.update(d.get("sources") or {})
        else: errs.append(f"checklist file {cfg['checklist']} not found")
    for sid, s in srcs.items():
        if s.get("kind") not in CHECKLIST_KINDS: errs.append(f"source {sid}: kind {s.get('kind')!r} not in {sorted(CHECKLIST_KINDS)}")
        if s.get("era") not in ("current", "historic", "both"): errs.append(f"source {sid}: era must be current/historic/both")
    return fams, srcs, errs


def checklist(b, cfg, words, hk):
    """-> None, or {families: [...], listed, present, missing, unconfirmed, sources, errors}"""
    fams, srcs, errs = load_checklist(b, cfg)
    if not fams: return None
    out, seen = [], set()
    for f in fams:
        rows = []
        for m in f.get("models") or []:
            for sid in m.get("src") if isinstance(m.get("src"), list) else [m.get("src")]:
                if sid and sid not in srcs: errs.append(f"{f.get('family')}/{m.get('model')}: source {sid} not declared")
            k = key(m.get("model"), words)
            if not k or k in seen: continue
            seen.add(k)
            rows.append({"model": m.get("model"), "name": m.get("name"), "src": m.get("src"), "present": sorted(hk.get(k, []))})
        out.append({"family": f.get("family"), "status": f.get("status"), "models": rows,
                    "unconfirmed": list(f.get("unconfirmed") or []), "note": f.get("note")})
    allr = [r for f in out for r in f["models"]]
    return {"families": out, "listed": len(allr), "present": sum(1 for r in allr if r["present"]),
            "missing": sum(1 for r in allr if not r["present"]), "unconfirmed": sum(len(f["unconfirmed"]) for f in out),
            "sources": srcs, "errors": errs}


def write_report(out_dir, brands=None, offline=False, refresh=False, log=print):
    """Write model-gaps.json and model-gaps.md into out_dir. Returns (json_path, md_path)."""
    conf = load_conf()
    brands = brands or sorted(b for b in conf if not str(b).startswith("_"))
    F = Fetcher(offline=offline, refresh=refresh)
    out_json = os.path.join(out_dir, "model-gaps.json")
    out_md = os.path.join(out_dir, "model-gaps.md")
    prev = json.load(open(out_json)) if os.path.exists(out_json) else {"brands": {}}
    res = dict(prev.get("brands") or {}) if brands and set(brands) != set(b for b in conf if not str(b).startswith("_")) else {}
    for b in brands:
        cfg = conf.get(b) or {}
        words = brand_words(b, cfg)
        if not cfg.get("sources"):
            # no machine-readable maker catalog: coverage is UNKNOWN, never "0 missing" (review Nov 4: Shark Rocket gap)
            hk = have_keys(b, words)
            res[b] = {"label": cfg.get("label", b), "known": None, "have": len({i for s in hk.values() for i in s}), "missing": None,
                      "coverage": "UNKNOWN (no catalog)", "needs": cfg.get("needs") or "no machine-readable catalog configured",
                      "sources": [], "missing_items": [], "present_items": 0, "checklist": checklist(b, cfg, words, hk)}
            continue
        items, st = collect(b, cfg, F, log=log)
        hk = have_keys(b, words)
        cov = {key(m, words): why for m, why in (cfg.get("covered") or {}).items()}  # listed name that existing pages cover under other numbers
        for i in items:
            if i["key"] in cov: i["covered_by"] = cov[i["key"]]
        missing = sorted((i for i in items if i["key"] not in hk and i["key"] not in cov), key=lambda i: i["key"])
        res[b] = {"label": cfg.get("label", b), "known": len(items), "have": len({i for s in hk.values() for i in s}),
                  "present_items": len(items) - len(missing), "missing": len(missing), "needs": cfg.get("needs"),
                  "coverage": "catalog", "sources": st, "missing_items": missing, "checklist": checklist(b, cfg, words, hk)}
    out = {"generated": datetime.date.today().isoformat(), "brands": dict(sorted(res.items()))}
    os.makedirs(out_dir, exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as f: json.dump(out, f, indent=1, ensure_ascii=False, sort_keys=False); f.write("\n")
    with open(out_md, "w", encoding="utf-8") as f: f.write(markdown(out))
    tot = sum(r["missing"] or 0 for r in res.values())
    unk = sorted(b for b, r in res.items() if r.get("known") is None)
    log(f"gap report: {len(res)} brands, {sum(r['known'] or 0 for r in res.values())} listed models, {tot} missing; "
        f"{len(unk)} brands with UNKNOWN coverage (no catalog) -> {out_md}")
    return out_json, out_md


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("brands", nargs="*")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--out", default=OUT_DIR, help="directory for model-gaps.json and model-gaps.md (default: site/out)")
    a = ap.parse_args()
    write_report(a.out, brands=a.brands or None, offline=a.offline, refresh=a.refresh)


def markdown(out):
    rows = sorted(out["brands"].items(), key=lambda kv: (-(kv[1]["missing"] or 0), kv[1]["known"] is None, kv[0]))
    L = ["# Missing-model gap report", "",
         f"Generated by `python3 tools/gap_report.py` on {out['generated']} (dates ET). Sources per brand: `tools/gap_sources/`.",
         "**Listed** = distinct model keys on the brand's own public pages that the crawler may read. **Model pages** = pages we have for the brand (all tiers).",
         "**Present** = listed models we already have. **Missing** = listed but not in `data/models`. Fill one with `tools/add_model.py` (README, \"Missing a model?\").",
         "A brand with no readable source shows why under *Needs*.", "",
         "| Brand | Listed | Present | Missing | Model pages | Needs |", "|---|---:|---:|---:|---:|---|"]
    for b, r in rows:
        L.append(f"| {r['label']} (`{b}`) | {'' if r['known'] is None else r['known']} | {'' if r['known'] is None else r['present_items']} | "
                 f"{'UNKNOWN' if r['missing'] is None else r['missing']} | {r['have']} | {r.get('needs') or ''} |")
    unk = [(b, r) for b, r in rows if r.get("known") is None]
    L += ["", "## Brands with UNKNOWN coverage (no catalog)", "",
          "These brands have no machine-readable maker catalog, so the report **cannot** say how many models are missing.",
          "A blank *Missing* above means unknown, not zero. A third-party family checklist (`checklist:` in `tools/gap_sources/`)",
          "makes gaps visible anyway; retailer and other third-party listings only back Tier C rows (model number + listing quote).", "",
          "| Brand | Model pages | Checklist families | Checklist models | Present | Missing | Unconfirmed names | Why no catalog |",
          "|---|---:|---:|---:|---:|---:|---:|---|"]
    for b, r in unk:
        c = r.get("checklist") or {}
        L.append(f"| {r['label']} (`{b}`) | {r['have']} | {len(c.get('families') or []) or 'none'} | {c.get('listed', '')} | {c.get('present', '')} | "
                 f"{c.get('missing', '')} | {c.get('unconfirmed', '')} | {r.get('needs') or ''} |")
    for b, r in rows:
        c = r.get("checklist")
        if not c: continue
        L += ["", f"### {r['label']} family checklist (third-party sources)", ""]
        for e in c["errors"]: L.append(f"- checklist error: {e}")
        for f in c["families"]:
            miss = [m["model"] for m in f["models"] if not m["present"]]
            L.append(f"- **{f['family']}**: {len(f['models'])} listed, {len(f['models']) - len(miss)} present"
                     + (f"; missing: {', '.join(miss)}" if miss else "")
                     + (f"; unconfirmed: {', '.join(map(str, f['unconfirmed']))}" if f["unconfirmed"] else ""))
        L += ["", "Sources: " + "; ".join(f"`{k}` ({v.get('kind')}, {v.get('era')}) {v.get('url')}" for k, v in sorted(c["sources"].items()))]
    L += ["", "## Source status", ""]
    for b, r in rows:
        for s in r.get("sources") or []:
            if s["problem_count"]:
                L.append(f"- **{b}** {s['kind']} `{s['where']}`: {s['problem_count']} page(s) not read, e.g. " +
                         "; ".join(f"{p['url']} ({p['status']})" for p in s["problems"][:3]))
    if L[-1] == "": L.append("No source problems.")
    L += ["", "## Missing models by brand", ""]
    if not any(r["missing_items"] for r in out["brands"].values()): L += ["None: every listed model has a page.", ""]
    for b, r in rows:
        if not r["missing_items"]: continue
        L += [f"### {r['label']} ({r['missing']})", "", "| Model | Name as listed | Source |", "|---|---|---|"]
        for i in r["missing_items"]:
            L.append(f"| {i['model']} | {i['name'].replace('|', '/')} | {i['url']} |")
        L.append("")
    L += ["## How to fill a gap", "",
          "1. `python3 tools/gap_report.py BRAND` re-reads the brand's sources (cached under `cache/crawl/`; `--offline` uses the cache only).",
          "2. `python3 tools/add_model.py from-gaps BRAND` adds every missing row as Tier C (model number + the listing's own quote).",
          "   One model: `python3 tools/add_model.py c --brand B --model M --url URL`.",
          "3. Promote: `python3 tools/add_model.py b ... --promote` when the maker's page has a readable spec table (Tier B, auto-extracted);",
          "   hand-check quotes against a registered source (`tools/fetch.py`) and add a family for Tier A.",
          "4. `python3 tools/validate.py` and `python3 site/build.py`, then re-run this report.", "",
          "New brand: add `tools/gap_sources/<brand>.yaml` and a host in `tools/crawl_brands.yaml` (`status: intake`).", ""]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
