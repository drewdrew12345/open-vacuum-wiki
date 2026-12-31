#!/usr/bin/env python3
"""Add a missing model to data/ (the single source of truth): new files only, never a rewrite.

Tier C (model number known, with the manufacturer page that lists it):
  python3 tools/add_model.py from-gaps roborock [--only S6,S6-MaxV] [--limit 20] [--dry-run]
      every missing item of that brand in reports/model-gaps.json (run tools/gap_report.py first)
  python3 tools/add_model.py c --brand lindhaus --model "Valzer Digital" --url https://lindhaus.com/us/product/valzer-digital/ \
      [--quote "title: Valzer Digital"] [--type upright --subtype commercial] [--dry-run]
      one row; the quote defaults to the page's <title>, and must be printed on the cached page

Tier B (auto-extracted label/value pairs from the manufacturer's own product page):
  python3 tools/add_model.py b --brand lindhaus --model "Valzer Digital" --url URL --type upright [--promote] [--dry-run]
      --promote replaces this brand's Tier C row for the same model number, when that row holds only the Tier C fields

  python3 tools/add_model.py --selftest     # offline: no network, temp tree; CI runs this

Rules (reports/data-sot.md, reports/model-gaps.md):
  * writes only NEW files under data/models/<brand>/ and APPENDS new source entries to data/sources-auto/<brand>.yaml;
    refuses to overwrite a file, to reuse a source id for another URL, or to add a model number (or alias) a page of
    the same brand already has;
  * the page must be cached by the polite crawler (tools/crawl.py; fetched through it when missing, unless --offline),
    on a host listed for the brand in tools/crawl_brands.yaml (the validator accepts nothing else for Tier B/C);
  * every value is checked against the cached page before the file is written: the model number must be in the quote,
    the quote's text must be on the page; Tier B specs come only from the page's own label/value table;
  * nothing is inferred: a type is set only when the maker's own wording (title/category) names it, else `unknown` (C).
Then run python3 tools/validate.py and python3 site/build.py. To promote further (B -> A), hand-edit the YAML with
quotes from a cached manual (README "Missing a model?").
"""
import os, re, sys, json, glob, hashlib, datetime, argparse, urllib.parse, html
import yaml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.environ.get("VW_ADD_MODEL_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TODAY = datetime.date.today().isoformat()
C_KEYS = {"kind", "tier", "id", "brand", "name", "model_number", "type", "subtype", "type_basis", "sources", "status", "region"}


def P(*a): return os.path.join(ROOT, *a)


def norm(s):
    from srctext import norm as _n
    return _n(s)


def value_in_quote(v, q):
    from srctext import value_in_quote as _v
    return _v(v, q)


def slug(s): return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", html.unescape(str(s)).lower().replace("+", " plus "))).strip("-")


def crawl_hosts(brand):
    cfg = yaml.safe_load(open(P("tools", "crawl_brands.yaml"))) or {}
    return set((cfg.get(brand) or {}).get("hosts") or []), (cfg.get(brand) or {}).get("status")


def page_text(body):
    """same text the validator matches against (tools/validate.py cached_page_text)"""
    raw = html.unescape(body.decode("utf-8", "replace"))
    return norm(re.sub(r"<[^>]+>", " ", raw)) + " " + norm(raw) + " " + norm(raw.replace('\\"', '"').replace("\\/", "/"))


class Cache:
    def __init__(self, offline=False):
        self.offline = offline
        import crawl
        self.crawl = crawl
        self.cr = crawl.Crawler()
        if ROOT != os.path.dirname(os.path.dirname(os.path.abspath(__file__))):
            crawl.CACHE = P("cache", "crawl")  # selftest tree

    def get(self, url):
        meta, body = self.cr.cached(url)
        if meta and meta["status"] == 200: return meta, body
        if self.offline: raise SystemExit(f"refused: {url} is not in the crawl cache and --offline is set")
        meta, body = self.cr.get(url)
        if meta["status"] != 200: raise SystemExit(f"refused: {url} answered HTTP {meta['status']}")
        return meta, body


# ---------------------------------------------------------------- registry (append-only)
def all_sources():
    import sources as source_registry
    reg = source_registry.load_sources(ROOT, include_auto=False)
    owner = {}
    for sid, (brand, entry) in source_registry.load_auto(ROOT).items():
        reg[sid] = entry
        owner[sid] = brand
    return reg, owner


def register_auto(brand, url, title, meta, body, dry=False):
    """-> source id for this URL in data/sources-auto/<brand>.yaml (appended when new; never rewritten)"""
    reg, owner = all_sources()
    for sid, s in reg.items():
        if s.get("url") == url and owner.get(sid) == brand: return sid
    path = urllib.parse.urlsplit(url).path.strip("/").split("/")[-1] or urllib.parse.urlsplit(url).netloc
    sid = f"{brand}-gap-{slug(path)[:48]}".rstrip("-")
    if sid in reg: sid = f"{sid}-{hashlib.sha1(url.encode()).hexdigest()[:6]}"
    if sid in reg: raise SystemExit(f"refused: source id {sid} already registered for another URL")
    label = brand_label(brand)
    entry = {"extractor": "add_model/1", "pages": 1, "publisher": label, "retrieved": meta.get("retrieved") or TODAY,
             "sha256": hashlib.sha256(body).hexdigest(), "source_type": "mfr_product_page_auto", "text_extractable": True,
             "title": f"{label} page: {title}"[:200], "url": url}
    block = yaml.safe_dump({sid: entry}, sort_keys=False, allow_unicode=True, width=200)
    fp = P("data", "sources-auto", f"{brand}.yaml")
    if not dry:
        import evidence
        evidence.require_evidence(entry["sha256"])
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        prev = open(fp, encoding="utf-8").read() if os.path.exists(fp) else ""
        with open(fp, "a", encoding="utf-8") as f:
            if prev and not prev.endswith("\n"): f.write("\n")
            f.write(block)
    return sid


def brand_label(brand):
    try:
        import gap_report
        lab = ((gap_report.load_conf(ROOT).get(brand) or {}).get("label"))
        if lab: return lab
    except Exception: pass
    hosts = yaml.safe_load(open(P("tools", "crawl_brands.yaml"))) or {}
    return (hosts.get(brand) or {}).get("name") or brand.title()


# ---------------------------------------------------------------- duplicate guard
def existing_keys(brand):
    import gap_report
    conf = gap_report.load_conf(ROOT) if (os.path.exists(P("tools", "gap_sources.yaml")) or os.path.isdir(P("tools", "gap_sources"))) else {}
    words = gap_report.brand_words(brand, conf.get(brand) or {})
    out = {}
    for fp in sorted(glob.glob(P("data", "models", brand, "*.yaml"))):
        d = yaml.safe_load(open(fp)) or {}
        for v in [(d.get("model_number") or {}).get("v")] + [a.get("v") for a in d.get("aliases") or []]:
            k = gap_report.key(v, words)
            if k: out.setdefault(k, []).append((d.get("id"), d.get("tier", "A"), fp))
    return out, words


def write_new(doc, dry=False, replace=None):
    fp = P("data", "models", doc["brand"], doc["id"] + ".yaml")
    clash = [f for f in glob.glob(P("data", "models", "*", doc["id"] + ".yaml")) if f != replace]
    if clash: raise SystemExit(f"refused: {os.path.relpath(clash[0], ROOT)} already exists (add_model never overwrites)")
    txt = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=200)
    if not dry:
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        if replace and replace != fp: os.remove(replace)
        with open(fp, "x" if not replace or replace != fp else "w", encoding="utf-8") as f: f.write(txt)
    return fp, txt


def claim(v, sid, loc, quote, method, retrieved, conf="medium", note=None, unit=None, derived=None):
    c = {"v": v}
    if unit: c["unit"] = unit
    c.update({"src": sid, "loc": loc, "quote": quote[:300], "conf": conf, "method": method, "retrieved": retrieved})
    if derived: c["derived"] = derived
    if note: c["note"] = note
    return c


def check_claim(c, text):
    raw = c["quote"].split(": ", 1)[-1]
    if not c.get("derived") and not value_in_quote(c["v"], c["quote"]): raise SystemExit(f"refused: value {c['v']!r} is not in quote {c['quote']!r}")
    if c["method"] != "shopify_json" and norm(raw) not in text: raise SystemExit(f"refused: quote text {raw[:60]!r} is not on the cached page")


def title_of(body):
    import gap_report
    return gap_report.page_title(body)


# ---------------------------------------------------------------- Tier C
def make_c(brand, model, url, quote=None, method=None, loc=None, name=None, typ=None, subtype=None, type_words=None,
           source_url=None, C=None, dry=False):
    hosts, _ = crawl_hosts(brand)
    src_url = source_url or url
    host = urllib.parse.urlsplit(src_url).netloc
    if host not in hosts: raise SystemExit(f"refused: {host} is not a manufacturer host for {brand} in tools/crawl_brands.yaml")
    meta, body = C.get(src_url)
    text = page_text(body)
    if not quote:
        t, where = title_of(body)
        if not t: raise SystemExit(f"refused: no <title> on {src_url}; pass --quote")
        quote, method, loc = f"title: {t}", "page_title", where
    method = method or "page_title"
    keys, words = existing_keys(brand)
    import gap_report
    k = gap_report.key(model, words)
    if k in keys: return None, f"skip {brand} {model}: already have {keys[k][0][0]}"
    label = brand_label(brand)
    title_txt = quote.split(": ", 1)[-1]
    sid = register_auto(brand, src_url, title_txt if method == "page_title" else (name or model), meta, body, dry=dry)
    ret = meta.get("retrieved") or TODAY
    mn = claim(model, sid, loc or ("product URL in sitemap" if method == "sitemap" else "title"), quote, method, ret,
               note={"sitemap": "model number printed in the manufacturer's own product URL; product page not read",
                     "page_title": "model name as printed in the title of the manufacturer's own page; the regulatory model number is not on the page",
                     "shopify_json": "model name as printed in the manufacturer's store catalogue title"}.get(method))
    check_claim(mn, text)
    nm = name or f"{label} {model}"
    if not re.search(re.escape(label), nm, re.I): nm = f"{label} {nm}"
    doc = {"kind": "model", "tier": "C", "id": f"{brand}-{slug(model)}", "brand": brand, "name": nm, "model_number": mn,
           "type": typ or "unknown"}
    if subtype: doc["subtype"] = subtype
    if typ and type_words:
        tb = claim(type_words, sid, mn["loc"], quote, method, ret, note="wiki type mapped from the maker's own wording in the quote")
        check_claim(tb, text); doc["type_basis"] = tb
    doc.update({"sources": [sid], "status": "stub"})
    fp, _ = write_new(doc, dry=dry)
    return doc, f"{'would add' if dry else 'added'} C {os.path.relpath(fp, ROOT)}"


# ---------------------------------------------------------------- Tier B
SPEC_REJECT = re.compile(r"on handle|full tank|shipping|package|gross|packed|carton|box", re.I)  # not the machine's own figure
RANGE = re.compile(r"\d\s*[-\u2013/]\s*\d")
PLACEHOLDER = re.compile(r"^\W*(?:[-\u2013\u2014]|n/?a|none|tbd)?\W*(?:ft|in|lb|kg|w|v|min|gal|l|m)?\W*$", re.I)
EXTRA_MAP = [  # label regex, value regex (one number + unit), key, unit; single values only (ranges stay listed)
    (r"^water ?lift", r"^(\d+(?:\.\d+)?)\s*in\.?\s*H2O$", "water_lift_in", "in H2O"),
    (r"^air ?flow", r"^(\d+(?:\.\d+)?)\s*CFM$", "airflow_cfm", "CFM"),
    (r"^working width|^cleaning width|^cleaning path", r"^(\d+(?:\.\d+)?)\s*in\.?$", "cleaning_width_in", "in"),
    (r"^bag capacity", r"^(\d+(?:\.\d+)?)\s*gal$", "bag_capacity", "gal"),
    (r"^(?:net )?weight", r"^(\d+(?:\.\d+)?)\s*lbs?\.?$", "weight_lb", "lb"),
    (r"^power cord length|^cord length", r"^(\d+(?:\.\d+)?)\s*ft$", "cord_length_ft", "ft"),
    (r"^sound|^noise", r"^(\d+(?:\.\d+)?)\s*dB\(?A\)?$", "sound_dba", "dB(A)"),
]


def table_pairs(htm):
    import extract_b
    out = []
    for l, v, _ in extract_b.generic_pairs(htm) or extract_b.labelled_pairs(htm):
        if PLACEHOLDER.match(v) or extract_b.SKIP_LISTED.search(l): continue
        out.append((l, v))
    return list(dict.fromkeys(out))


def breadcrumb(htm):
    import extract_b
    return [c for c in extract_b._crumbs(htm) if c]


def alias_claims(specs):
    """--alias 'VALUE@SID@QUOTE': another name a registered source (data/sources.yaml, e.g. a cached manual) prints for
    this machine; the quote must be on a page of that source (exact case) and contain VALUE; loc = that page"""
    import srctext
    out = []
    for a in specs or []:
        v, sid, q = a.split("@", 2)
        if not value_in_quote(v, q): raise SystemExit(f"refused: alias {v!r} is not in its quote")
        pg = srctext.find_exact(sid, q)
        if not pg: raise SystemExit(f"refused: alias quote {q[:60]!r} is not in cache/txt/{sid}.txt")
        out.append({"v": v, "src": sid, "loc": f"p.{pg[0]}", "quote": q, "conf": "high", "note": "name printed in the manufacturer's manual for this machine"})
    return out


def make_b(brand, model, url, typ, subtype=None, type_words=None, C=None, dry=False, promote=False, region=None, aliases=None):
    import extract_b, gap_report
    hosts, status = crawl_hosts(brand)
    host = urllib.parse.urlsplit(url).netloc
    if host not in hosts: raise SystemExit(f"refused: {host} is not a manufacturer host for {brand} in tools/crawl_brands.yaml")
    if status == "tier_c_only": raise SystemExit(f"refused: {brand} is tier_c_only in tools/crawl_brands.yaml")
    meta, body = C.get(url); htm = body.decode("utf-8", "replace"); text = page_text(body)
    t, where = title_of(body)
    if not t: raise SystemExit(f"refused: no title on {url}")
    keys, words = existing_keys(brand)
    k = gap_report.key(model, words); replace = None
    if k in keys:
        hits = keys[k]
        if promote and len(hits) == 1 and hits[0][1] == "C":
            old = yaml.safe_load(open(hits[0][2]))
            extra = set(old) - C_KEYS
            if extra: raise SystemExit(f"refused: {hits[0][0]} has fields beyond a Tier C row ({sorted(extra)}); edit it by hand")
            replace = hits[0][2]
        else:
            return None, f"skip {brand} {model}: already have {hits[0][0]} (tier {hits[0][1]})" + ("" if not promote else "; --promote only replaces one plain Tier C row")
    sid = register_auto(brand, url, t, meta, body, dry=dry); ret = meta.get("retrieved") or TODAY
    if value_in_quote(model, f"title: {t}"):
        mn = claim(model, sid, where, f"title: {t}", "page_title", ret, note="model name as printed in the title of the manufacturer's own page")
    else:  # some pages title the category ("Upright vacuum and electric broom") and print the model in the h1
        h1 = next((" ".join(html.unescape(re.sub(r"<[^>]+>", " ", x)).split()) for x in re.findall(r"(?s)<h1[^>]*>(.*?)</h1>", htm)), "")
        mn = claim(model, sid, "h1", f"h1: {h1}", "page_title", ret, note="model name as printed in the main heading of the manufacturer's own page")
    check_claim(mn, text)
    doc = {"kind": "model", "tier": "B", "id": f"{brand}-{slug(model)}", "brand": brand,
           "name": f"{brand_label(brand)} {model}", "model_number": mn, "type": typ}
    if subtype: doc["subtype"] = subtype
    crumbs = breadcrumb(htm)
    tw = type_words
    if tw:
        if norm(tw) in norm(t): tb = claim(tw, sid, where, f"title: {t}", "page_title", ret)
        else:
            crumb = next((c for c in crumbs if norm(tw) in norm(c)), None)
            if not crumb: raise SystemExit(f"refused: type words {tw!r} are neither in the title nor in the page's breadcrumb {crumbs}")
            tb = claim(tw, sid, "JSON-LD BreadcrumbList", f"breadcrumb: {crumb}", "jsonld", ret)
        tb["note"] = "wiki type mapped from the manufacturer's own category or product name"
        check_claim(tb, text); doc["type_basis"] = tb
    if region: doc["region"] = region
    al = alias_claims(aliases)
    if al:
        for c in al:
            if gap_report.key(c["v"], words) in keys: raise SystemExit(f"refused: alias {c['v']} is already on {keys[gap_report.key(c['v'], words)][0][0]}")
        doc["aliases"] = al
    specs, listed = {}, []
    for l, v in table_pairs(htm):
        if SPEC_REJECT.search(l) or re.fullmatch(r"0+(?:[.,]0+)?\s*\D{0,6}", v.strip()) or RANGE.search(v) or re.search(r"\bmin\.?\s+med|\bmin\.?\s*[-/]\s*max", l, re.I):  # "62-63-65 dB(A)": one value per setting -> listed, never a spec
            listed.append({"label": l, "value": v}); continue
        r = extract_b.map_pair(l, v, typ)
        mk = None
        if r and r[0] != "part": mk = (r[0], r[1], r[2], r[3])
        else:
            for lre, vre, kk, unit in EXTRA_MAP:
                m = re.search(vre, v.strip(), re.I)
                if re.search(lre, l, re.I) and m: mk = (kk, m.group(1), unit, None); break
        if mk and mk[0] not in specs:
            kk, val, unit, der = mk
            c = claim(str(val), sid, "spec table", f"{l}: {v}", "spec_table", ret, conf="high", unit=unit, derived=der)
            try: check_claim(c, text)
            except SystemExit: listed.append({"label": l, "value": v}); continue
            specs[kk] = c
        else:
            listed.append({"label": l, "value": v})
    doc["specs"] = specs
    if listed: doc["listed_attributes"] = listed[:40]
    doc["auto"] = {"extractor": "add_model/1:table_pairs", "page_url": url, "retrieved": ret, "confidence": "medium", "skus": [model]}
    doc["sources"] = [sid] + sorted({c["src"] for c in al} - {sid})
    facts = 1 + (1 if "type_basis" in doc else 0) + len(specs) + len(al)
    doc["status"] = "partial" if facts >= 5 else "stub"
    fp, _ = write_new(doc, dry=dry, replace=replace)
    return doc, f"{'would add' if dry else ('promoted' if replace else 'added')} B {os.path.relpath(fp, ROOT)} ({len(specs)} specs, {len(listed)} listed)"


# ---------------------------------------------------------------- from the gap report
def from_gaps(brand, only=None, limit=None, dry=False, C=None, tier="C"):
    gp = next((p for p in (P("site", "out", "model-gaps.json"), P("reports", "model-gaps.json")) if os.path.exists(p)), None)
    if not gp: raise SystemExit("no model-gaps.json; run python3 tools/gap_report.py or python3 site/build.py first")
    r = (json.load(open(gp)).get("brands") or {}).get(brand)
    if not r: raise SystemExit(f"{brand} is not in reports/model-gaps.json")
    items = r["missing_items"]
    if only:
        want = {s.strip().lower() for s in only.split(",")}
        items = [i for i in items if i["model"].lower() in want or i["key"] in want]
    n = 0
    for it in items:
        if limit and n >= limit: break
        try:
            doc, msg = make_c(brand, it["model"], it["url"], quote=it["quote"], method=it["method"], loc=it.get("loc"),
                              typ=it.get("type"), subtype=it.get("subtype"), type_words=it.get("type_words"),
                              source_url=it.get("source_url"), C=C, dry=dry)
        except SystemExit as e:
            doc, msg = None, f"skip {brand} {it['model']}: {e}"
        print(msg); n += 1 if doc else 0
    print(f"{brand}: {n} row(s) {'would be ' if dry else ''}added")


# ---------------------------------------------------------------- offline self test (CI)
def selftest():
    import tempfile, shutil, socket
    def no_net(*a, **k): raise RuntimeError("network blocked in selftest")
    socket.socket.connect = no_net; socket.create_connection = no_net
    tmp = tempfile.mkdtemp(prefix="vw-add-model-")
    saved_evidence = os.environ.pop("EVIDENCE_DIR", None)
    try:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for d in ("tools", "schema"): os.makedirs(os.path.join(tmp, d))
        shutil.copy(os.path.join(here, "schema", "wiki.schema.yaml"), os.path.join(tmp, "schema"))
        open(os.path.join(tmp, "tools", "crawl_brands.yaml"), "w").write("acme:\n  name: Acme\n  hosts: [acme.example]\n  status: active\n")
        open(os.path.join(tmp, "tools", "gap_sources.yaml"), "w").write("acme:\n  label: Acme\n  sources: []\n")
        os.makedirs(os.path.join(tmp, "data", "models", "acme")); open(os.path.join(tmp, "data", "sources.yaml"), "w").write("{}\n")
        url = "https://acme.example/product/zx-100/"
        page = (b"<html><head><title>Acme ZX-100 Upright Vacuum - Acme</title></head><body><table>"
                b"<tr><td>Weight</td><td>12 lbs</td></tr><tr><td>Power cord length</td><td>- ft</td></tr>"
                b"<tr><td>Air flow</td><td>51 CFM</td></tr></table></body></html>")
        import crawl
        crawl.CACHE = os.path.join(tmp, "cache", "crawl")
        cr = crawl.Crawler(); cr._store(crawl.to_uri(url), 200, page, {}, url)
        global ROOT; old = ROOT; ROOT = tmp
        try:
            C = Cache(offline=True)
            doc, msg = make_c("acme", "ZX-100", url, C=C, typ="upright", type_words="Upright")
            assert doc and doc["tier"] == "C" and doc["model_number"]["quote"] == "title: Acme ZX-100 Upright Vacuum - Acme", doc
            assert os.path.exists(P("data", "models", "acme", "acme-zx-100.yaml"))
            d2, msg2 = make_c("acme", "zx 100", url, C=C)
            assert d2 is None and "already have" in msg2, msg2                       # duplicate key refused
            try: make_c("acme", "ZX-200", url, C=C); raise AssertionError("value not in quote must be refused")
            except SystemExit as e: assert "not in quote" in str(e), e
            try: make_c("acme", "ZX-100", "https://other.example/x", C=C); raise AssertionError("foreign host must be refused")
            except SystemExit as e: assert "not a manufacturer host" in str(e)
            src = open(P("data", "sources-auto", "acme.yaml")).read()
            assert src.count("url: " + url) == 1                                       # registry: appended once
            b, msgb = make_b("acme", "ZX-100", url, "upright", type_words="Upright", C=C, promote=True)
            assert b["tier"] == "B" and b["specs"]["weight_lb"]["v"] == "12" and b["specs"]["airflow_cfm"]["v"] == "51", b
            assert not any(a["value"].strip() == "- ft" for a in b.get("listed_attributes") or [])
            try: Cache(offline=True).get("https://acme.example/not-cached"); raise AssertionError("offline fetch must refuse")
            except SystemExit as e: assert "not in the crawl cache" in str(e)
            import jsonschema
            s = yaml.safe_load(open(P("schema", "wiki.schema.yaml"))); s.pop("oneOf", None); s["$ref"] = "#/$defs/model"
            jsonschema.validate(yaml.safe_load(open(P("data", "models", "acme", "acme-zx-100.yaml"))), s)
        except ImportError:
            pass  # jsonschema absent (CI installs only pyyaml): the build's schema check covers data/
        finally:
            ROOT = old
        print("add_model selftest: OK (offline; new-file-only writes, duplicate/host/quote refusals, C->B promote)")
    finally:
        if saved_evidence is None:
            os.environ.pop("EVIDENCE_DIR", None)
        else:
            os.environ["EVIDENCE_DIR"] = saved_evidence
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    if "--selftest" in sys.argv: return selftest()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    g = sp.add_parser("from-gaps"); g.add_argument("brand"); g.add_argument("--only"); g.add_argument("--limit", type=int)
    for name in ("c", "b"):
        x = sp.add_parser(name); x.add_argument("--brand", required=True); x.add_argument("--model", required=True); x.add_argument("--url", required=True)
        x.add_argument("--type", required=(name == "b")); x.add_argument("--subtype"); x.add_argument("--type-words", required=(name == "b"), help="the maker's own words for the type, printed in the title or breadcrumb (Tier B needs them)")
        if name == "c": x.add_argument("--quote"); x.add_argument("--method", choices=["page_title", "sitemap", "shopify_json", "jsonld", "spec_table", "url"]); x.add_argument("--loc"); x.add_argument("--name"); x.add_argument("--source-url")
        else: x.add_argument("--promote", action="store_true"); x.add_argument("--region"); x.add_argument("--alias", action="append", help="VALUE@SOURCE_ID@QUOTE (repeatable)")
    for x in list(sp.choices.values()): x.add_argument("--dry-run", action="store_true"); x.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    C = Cache(offline=a.offline)
    if a.cmd == "from-gaps": return from_gaps(a.brand, a.only, a.limit, a.dry_run, C)
    if a.cmd == "c":
        doc, msg = make_c(a.brand, a.model, a.url, a.quote, a.method, a.loc, a.name, a.type, a.subtype, a.type_words, a.source_url, C, a.dry_run)
    else:
        doc, msg = make_b(a.brand, a.model, a.url, a.type, a.subtype, a.type_words, C, a.dry_run, a.promote, a.region, a.alias)
    print(msg)
    if a.dry_run and doc: print(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=200))


if __name__ == "__main__":
    main()
