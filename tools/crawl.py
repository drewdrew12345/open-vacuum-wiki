#!/usr/bin/env python3
"""Polite crawler for Tier B (auto-extracted) manufacturer product pages.

  python3 tools/crawl.py robots <host>                 # show the robots decision for our UA
  python3 tools/crawl.py fetch <url> [--fresh]          # one URL through the polite fetcher
  python3 tools/crawl.py sitemap <brand>               # list candidate product URLs from the brand's sitemaps

Rules (enforced here, not by convention):
  * identified user agent (UA below), robots.txt obeyed (Google-style matching: longest
    rule wins, Allow wins ties, `*` and `$` supported; Crawl-delay honoured if larger);
  * >= MIN_DELAY seconds between requests to the same host (robots.txt fetch included);
  * every response cached under cache/crawl/<host>/<sha1(url)>.{body,json}; cached copies
    are reused, so re-runs do not re-hit the site. When EVIDENCE_DIR is set, the body
    (including a cache hit) is also stored at $EVIDENCE_DIR/by-sha256/<sha256>;
  * retries with exponential backoff on 429 / 5xx / network errors (Retry-After honoured);
  * a redirect is followed only after the new address passes the same opt-out, block and
    robots.txt checks and the same delay;
  * NEVER bypasses blocks: 401/403/451, a captcha / bot-challenge page, or 429 after the
    retries marks the host blocked in cache/crawl/blocked.json and every later request to
    that host raises HostBlocked. No UA rotation, no proxies, no header tricks.
Per-brand settings live in tools/crawl_brands.yaml.
"""
import sys, os, re, json, time, hashlib, datetime, gzip, io, urllib.request, urllib.error, urllib.parse
import xml.etree.ElementTree as ET
import evidence

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "cache", "crawl")
UA = "VacuumWikiBot/0.1 (+https://github.com/drewdrew12345/open-vacuum-wiki; research crawler; facts only)"
# hosts whose owners asked us not to crawl (bot.html opt-out list). Checked before any request, cached or not.
OPTOUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crawl_optout.yaml")
def opted_out():
    try:
        import yaml
        return {str(e["host"]).lower() for e in (yaml.safe_load(open(OPTOUT_FILE)) or {}).get("hosts") or []}
    except FileNotFoundError:
        return set()
UA_TOKEN = "vacuumwikibot"
MIN_DELAY = 3.0  # plan floor is 2 s; 3 s after Shark's 403 (see progress.md)
RETRIES = 3
TIMEOUT = 45
BLOCK_MARKERS = [  # bot-challenge / block pages; seeing one means stop, never work around it
    r"<title>\s*Just a moment\.\.\.\s*</title>", r"Attention Required! \| Cloudflare", r"Sorry, you have been blocked",
    r"cf-chl-bypass|cf_chl_opt|/cdn-cgi/challenge-platform/h/[bg]/orchestrate", r"px-captcha|PerimeterX", r"_Incapsula_Resource",
    r"<title>\s*Access Denied\s*</title>", r"Pardon Our Interruption", r"<title>[^<]*captcha[^<]*</title>", r"g-recaptcha[^>]+data-sitekey.{0,2000}(verify you are|are you a robot)",
    r"geo\.captcha-delivery\.com|interstitial\.captcha-delivery", r"Request unsuccessful\. Incapsula",
]

def to_uri(url):
    """percent-encode non-ASCII characters (e.g. Shopify handles containing a trademark sign)"""
    return urllib.parse.quote(url, safe=":/?&=%#+,;@!$'()*~[]")

class HostBlocked(Exception): pass
class Disallowed(Exception): pass

def today():
    return datetime.date.today().isoformat()

def _blocked_path():
    return os.path.join(CACHE, "blocked.json")

def blocked_hosts():
    try: return json.load(open(_blocked_path()))
    except Exception: return {}

def mark_blocked(host, url, why):
    b = blocked_hosts()
    if host not in b:
        b[host] = {"url": url, "why": why, "when": datetime.datetime.now().isoformat(timespec="seconds")}
        os.makedirs(CACHE, exist_ok=True)
        json.dump(b, open(_blocked_path(), "w"), indent=1)
    log({"event": "blocked", "host": host, "url": url, "why": why})

def log(rec):
    os.makedirs(CACHE, exist_ok=True)
    rec = {"t": datetime.datetime.now().isoformat(timespec="seconds"), **rec}
    with open(os.path.join(CACHE, "log.jsonl"), "a") as f: f.write(json.dumps(rec) + "\n")

# ---------------------------------------------------------------- robots.txt
def parse_robots(text):
    """-> list of groups: (agents[list], rules[(allow:bool, pattern)], crawl_delay|None)"""
    groups, cur, last_was_agent = [], None, False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line: continue
        k, v = line.split(":", 1); k = k.strip().lower(); v = v.strip()
        if k == "user-agent":
            if not last_was_agent or cur is None:
                cur = {"agents": [], "rules": [], "delay": None}; groups.append(cur)
            cur["agents"].append(v.lower()); last_was_agent = True; continue
        last_was_agent = False
        if cur is None: continue
        if k in ("allow", "disallow"):
            if k == "disallow" and v == "": continue  # empty Disallow = allow all
            cur["rules"].append((k == "allow", v))
        elif k == "crawl-delay":
            try: cur["delay"] = float(v)
            except ValueError: pass
    return groups

def pick_group(groups, token=UA_TOKEN):
    best, best_len = None, -1
    for g in groups:
        for a in g["agents"]:
            if a != "*" and a in token and len(a) > best_len: best, best_len = g, len(a)
    if best: return best
    merged = {"agents": ["*"], "rules": [], "delay": None}
    for g in groups:
        if "*" in g["agents"]:
            merged["rules"] += g["rules"]; merged["delay"] = merged["delay"] or g["delay"]
    return merged

def _pat_re(p):
    anchored = p.endswith("$"); p = p[:-1] if anchored else p
    return re.compile(re.escape(p).replace(r"\*", ".*") + ("$" if anchored else ""))

def robots_allows(group, path):
    """Google spec: most specific (longest) matching rule wins; on a tie Allow wins."""
    best = None  # (len, allow)
    for allow, pat in group["rules"]:
        if _pat_re(pat).match(path):
            cand = (len(pat), allow)
            if best is None or cand[0] > best[0] or (cand[0] == best[0] and allow): best = cand
    return True if best is None else best[1]

MAX_GZIP_BYTES = 25 * 1024 * 1024


def gunzip_limited(body, max_bytes=MAX_GZIP_BYTES):
    """Decompress gzip up to max_bytes. Raises ValueError when the cap is exceeded."""
    with gzip.GzipFile(fileobj=io.BytesIO(body)) as handle:
        out = handle.read(max_bytes + 1)
    if len(out) > max_bytes:
        raise ValueError(f"gzip exceeds {max_bytes} bytes uncompressed")
    return out


class _RedirectCheck(urllib.request.HTTPRedirectHandler):
    def __init__(self, check):
        super().__init__()
        self._check = check

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if self._check:
            self._check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# ---------------------------------------------------------------- fetcher
class Crawler:
    def __init__(self, min_delay=MIN_DELAY):
        self.min_delay = min_delay; self.last = {}; self.robots = {}
        self.redirect_check = None  # optional extra check, called with each redirect target
        self._reading_robots = False

    def check(self, url):
        """Raise HostBlocked / Disallowed unless we may request url: opt-out list, blocked hosts, then robots.txt."""
        host = urllib.parse.urlsplit(url).netloc
        if host.lower() in opted_out(): raise HostBlocked(f"{host} opted out (tools/crawl_optout.yaml)")
        if host in blocked_hosts(): raise HostBlocked(f"{host} is marked blocked: {blocked_hosts()[host]['why']}")
        if self._reading_robots: return  # robots.txt itself may redirect; asking for its robots.txt again would loop
        if not self.allowed(url):
            if host in blocked_hosts(): raise HostBlocked(f"{host} is marked blocked: {blocked_hosts()[host]['why']}")
            log({"event": "robots_disallow", "url": url}); raise Disallowed(f"robots.txt disallows {url} for {UA_TOKEN}")

    def _on_redirect(self, newurl):
        if self.redirect_check: self.redirect_check(newurl)
        u = urllib.parse.urlsplit(newurl)
        if u.scheme not in ("http", "https"): raise Disallowed(f"redirect to {u.scheme}: address refused")
        self.check(newurl)
        self._wait(u.netloc)

    def _wait(self, host, extra=0.0):
        delay = max(self.min_delay, (self.robots.get(host) or {}).get("delay") or 0, extra)
        dt = time.time() - self.last.get(host, 0)
        if dt < delay: time.sleep(delay - dt)
        self.last[host] = time.time()

    def _raw(self, url, accept="*/*"):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept, "Accept-Encoding": "gzip", "Accept-Language": "en-US,en;q=0.8"})
        opener = urllib.request.build_opener(_RedirectCheck(self._on_redirect))
        try:
            r = opener.open(req, timeout=TIMEOUT)
            body, status, hdrs, final = r.read(), r.status, dict(r.headers), r.geturl()
        except urllib.error.HTTPError as e:
            body, status, hdrs, final = e.read() or b"", e.code, dict(e.headers or {}), getattr(e, "url", None) or url
        if (hdrs.get("Content-Encoding") or hdrs.get("content-encoding") or "").lower() == "gzip":
            try:
                body = gunzip_limited(body)
            except ValueError as exc:
                raise urllib.error.URLError(str(exc))
            except Exception:
                pass
        if self.redirect_check and final:
            self.redirect_check(final)
        return status, body, hdrs, final

    def robots_for(self, scheme, host):
        if host in self.robots: return self.robots[host]
        url = f"{scheme}://{host}/robots.txt"
        cp = self._cache_path(url)
        meta = json.load(open(cp + ".json")) if os.path.exists(cp + ".json") else None
        if meta and meta["status"] < 500 and meta["status"] != 429:
            status = meta["status"]; body = open(cp + ".body", "rb").read()
            evidence.store_evidence(body)
        else:
            self._wait(host)
            self._reading_robots = True
            try: status, body, hdrs, _ = self._raw(url, "text/plain")
            except Exception as e:
                status, body = 599, str(e).encode()
            finally: self._reading_robots = False
            self.last[host] = time.time()
            self._store(url, status, body, {}, url)
            log({"event": "robots", "host": host, "status": status})
        if status in (401, 403):
            rb = {"mode": "blocked", "status": status, "group": None, "delay": None}
            mark_blocked(host, url, f"robots.txt HTTP {status}")
        elif status >= 500 or status == 429:  # rules unknown for now, so stay out
            rb = {"mode": "disallow_all", "status": status, "group": None, "delay": None}
        elif status >= 400:
            rb = {"mode": "allow_all", "status": status, "group": {"rules": []}, "delay": None}
        else:
            g = pick_group(parse_robots(body.decode("utf-8", "replace")))
            rb = {"mode": "rules", "status": status, "group": g, "delay": g.get("delay"), "text": body.decode("utf-8", "replace")}
        self.robots[host] = rb
        return rb

    def allowed(self, url):
        u = urllib.parse.urlsplit(url)
        rb = self.robots_for(u.scheme, u.netloc)
        if rb["mode"] in ("blocked", "disallow_all"): return False
        path = (u.path or "/") + (("?" + u.query) if u.query else "")
        return robots_allows(rb["group"], path)

    def _cache_path(self, url):
        host = urllib.parse.urlsplit(url).netloc
        d = os.path.join(CACHE, host); os.makedirs(d, exist_ok=True)
        return os.path.join(d, hashlib.sha1(url.encode()).hexdigest())

    def _store(self, url, status, body, hdrs, final):
        cp = self._cache_path(url)
        open(cp + ".body", "wb").write(body)
        json.dump({"url": url, "final_url": final, "status": status, "retrieved": today(), "fetched_at": datetime.datetime.now().isoformat(timespec="seconds"),
                   "sha256": hashlib.sha256(body).hexdigest(), "content_type": hdrs.get("Content-Type") or hdrs.get("content-type"), "bytes": len(body), "ua": UA},
                  open(cp + ".json", "w"), indent=1)
        evidence.store_evidence(body)

    def cached(self, url):
        url = to_uri(url)
        cp = self._cache_path(url)
        if os.path.exists(cp + ".json"):
            body = open(cp + ".body", "rb").read()
            evidence.store_evidence(body)
            return json.load(open(cp + ".json")), body
        return None, None

    def get(self, url, fresh=False, accept="text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8"):
        """-> (meta, body). Raises HostBlocked / Disallowed. Non-2xx (e.g. 404) are returned, not raised."""
        url = to_uri(url)
        host = urllib.parse.urlsplit(url).netloc
        if not fresh:  # cached copies are served even for a blocked host (no network request)
            meta, body = self.cached(url)
            if meta and meta["status"] < 500 and meta["status"] != 429 and meta["status"] not in (401, 403, 451): return meta, body
        self.check(url)
        backoff = 4.0
        for attempt in range(RETRIES + 1):
            self._wait(host)
            try:
                status, body, hdrs, final = self._raw(url, accept)
            except (HostBlocked, Disallowed):  # a redirect led somewhere we may not go
                self.last[host] = time.time(); raise
            except Exception as e:
                status, body, hdrs, final = 599, str(e).encode(), {}, url
            self.last[host] = time.time()  # gap is measured from the end of the previous response
            log({"event": "get", "url": url, "status": status, "bytes": len(body), "attempt": attempt})
            if status in (401, 403, 451):
                self._store(url, status, body, hdrs, final)  # keep the block page as evidence
                mark_blocked(host, url, f"HTTP {status}"); raise HostBlocked(f"{host}: HTTP {status}")
            text_head = body[:200000].decode("utf-8", "replace")
            for pat in BLOCK_MARKERS:
                if re.search(pat, text_head, re.I | re.S):
                    self._store(url, status, body, hdrs, final)
                    mark_blocked(host, url, f"bot-challenge page (/{pat[:40]}/)"); raise HostBlocked(f"{host}: challenge page")
            if status == 429 or status >= 500:
                if attempt == RETRIES:
                    if status == 429:
                        mark_blocked(host, url, "HTTP 429 after retries"); raise HostBlocked(f"{host}: 429")
                    self._store(url, status, body, hdrs, final); return json.load(open(self._cache_path(url) + ".json")), body
                ra = (hdrs.get("Retry-After") or hdrs.get("retry-after") or "")
                wait = float(ra) if ra.isdigit() else backoff
                time.sleep(min(wait, 120)); backoff *= 2; continue
            self._store(url, status, body, hdrs, final)
            return json.load(open(self._cache_path(url) + ".json")), body

# ---------------------------------------------------------------- sitemaps
def sitemap_urls(cr, url, depth=0, seen=None):
    seen = seen if seen is not None else set()
    if url in seen or depth > 3: return []
    seen.add(url)
    meta, body = cr.get(url, accept="application/xml,text/xml;q=0.9,*/*;q=0.5")
    if meta["status"] != 200: return []
    if body[:2] == b"\x1f\x8b": body = gzip.decompress(body)
    try: root = ET.fromstring(body)
    except ET.ParseError: return []
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    out = []
    if root.tag.endswith("sitemapindex"):
        for loc in root.iter(ns + "loc"): out += sitemap_urls(cr, loc.text.strip(), depth + 1, seen)
    else:
        out += [loc.text.strip() for loc in root.iter(ns + "loc")]
    return out

def load_brands():
    import yaml
    return yaml.safe_load(open(os.path.join(ROOT, "tools", "crawl_brands.yaml")))

def candidates(cr, brand):
    cfg = load_brands()[brand]
    urls = []
    for sm in cfg.get("sitemaps") or []:
        urls += [u for u in sitemap_urls(cr, sm) if not re.search(r"\.(xml|xml\.gz)$", u)]
    for lp in cfg.get("listing_pages") or []:  # category pages that link to the machines (for sites whose product sitemap omits them)
        try:
            meta, body = cr.get(lp)
        except Exception as e:
            print(f"listing page {lp}: {e}", file=sys.stderr); continue
        if meta and meta.get("status") == 200:
            base = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(lp))
            urls += [base + h for h in re.findall(cfg["listing_href"], body.decode("utf-8", "replace"))]
    inc = re.compile(cfg["include"], re.I) if cfg.get("include") else None
    exc = re.compile(cfg["exclude"], re.I) if cfg.get("exclude") else None
    sku = re.compile(cfg["sku"]) if cfg.get("sku") else None
    out = []
    for u in dict.fromkeys(urls):
        last = u.rstrip("/").split("/")[-1].rsplit(".", 1)[0]
        if inc and not inc.search(u) and not (sku and sku.match(last)): continue
        if exc and exc.search(u): continue
        out.append(u)
    return out

def main(argv):
    cr = Crawler()
    if argv[:1] == ["robots"]:
        host = argv[1]; rb = cr.robots_for("https", host)
        print(json.dumps({k: v for k, v in rb.items() if k != "text"}, indent=1, default=str))
        for p in argv[2:]: print(p, robots_allows(rb["group"], p) if rb.get("group") else rb["mode"])
    elif argv[:1] == ["fetch"]:
        meta, body = cr.get(argv[1], fresh="--fresh" in argv); print(json.dumps(meta, indent=1))
    elif argv[:1] == ["sitemap"]:
        c = candidates(cr, argv[1]); print("\n".join(c)); print(len(c), "candidates", file=sys.stderr)
    else:
        print(__doc__)

if __name__ == "__main__":
    main(sys.argv[1:])
