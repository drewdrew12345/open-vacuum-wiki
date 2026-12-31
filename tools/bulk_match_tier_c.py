#!/usr/bin/env python3
"""Find official OEM URLs and promote.py quote lines for Tier C models.

Reads data/models/<brand>/*.yaml (tier C only). Does not write under data/.
Hosts and configured sitemaps come from tools/crawl_brands.yaml.

Sitemap discovery uses each host's configured sitemaps, Sitemap: lines in
robots.txt, and https://<host>/sitemap.xml. Sitemap indexes are followed.
A URL matches when the model number is a path or query token (case-insensitive).
A hyphenated code matches consecutive tokens or one squashed token. A longer
token does not match (NV3520 is not NV352).

Wayback CDX (https://web.archive.org/cdx/search/cdx) is limited to those maker
domains. Only HTTP 200 rows with a 14-digit timestamp are kept. The archive
URL is exactly https://web.archive.org/web/<14-digit-timestamp>id_/<original>.

--fetch downloads each candidate (the id_ URL when CDX has one, otherwise the
live URL) and keeps extracted body lines of at most 40 words that contain the
model number in exact case on a word boundary. Lines from nav, footer,
breadcrumbs, carousels, related cards, hidden or inert nodes, closed details,
templates, dialogs, tab panels, FAQs, review widgets, footnotes, comparison tables, and
multi-model tables are not ready and do not use a --max-lines slot. A table
is multi-model when any row names another model. h2–h6, title, and og:title
lines are not ready; an h1 on the model page may be. For type unknown, a form
word on that line, or on another short line outside those regions that does
not name a different model, is reported with a promote.py command (one line,
or --line N --form-line M). Set the page type to suggested_type before that
type_basis quote will pass verify_quotes.py. A model number with no digit is
reported and skipped.

Sitemap and sitemap-index URLs are fetched only when the host is on the brand
allowlist. Redirect targets are checked again. Private, loopback, link-local,
and metadata addresses (including 169.254.169.254) are refused. Gzipped
sitemaps and Content-Encoding: gzip bodies are decompressed only up to 25 MB.

OEM requests go through tools/crawl.py (identified UA, robots.txt, at least 3 s
per host, retries). CDX and Wayback id_ requests use a 2 s gap per host, a 45 s
timeout, and 3 retries. Re-runs reuse cache/crawl and cache/bulk-match.

Examples:
  python3 tools/bulk_match_tier_c.py --brand shark --limit 20
  python3 tools/bulk_match_tier_c.py --brands shark hoover --limit 10 --offset 10
  python3 tools/bulk_match_tier_c.py --brand bissell --limit 5 --fetch --format tsv
"""
import argparse
import csv
import gzip
import hashlib
import io
import ipaddress
import json
import os
import re
import shlex
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import copycheck
import crawl
import dom_lint
import verify_quotes as vq

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CDX_ENDPOINT = "https://web.archive.org/cdx/search/cdx"
UA = crawl.UA
MAX_WORDS = copycheck.QUOTE_FAIL  # 40; the quote cap promote.py / verify_quotes.py enforce
MAX_SITEMAP_BYTES = 25 * 1024 * 1024
SKIP_HOSTS = {"web.archive.org", "archive.org"}
_EXCLUDED_REASONS = {
    "nav", "footer", "breadcrumb", "carousel", "hidden", "tab", "faq", "footnote", "compare",
    "review", "related",
}
_WET_CLEAN_ONLY = ("hard floor", "floor washer")
_OTHER_CODE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]{2,}[-+]?"
    r"[A-Za-z0-9]*\d[A-Za-z0-9]*"
    r"(?:[/\-][A-Za-z0-9]+)?(?![A-Za-z0-9])"
)
_BRAND = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_TS14 = re.compile(r"^\d{14}$")
_SITEMAP_LINE = re.compile(r"(?im)^[ \t]*sitemap:[ \t]*(\S+)")
_ALNUM = re.compile(r"[A-Za-z0-9]+")

FIELDS = (
    "brand",
    "page",
    "model_number",
    "type",
    "via",
    "url",
    "archive_url",
    "timestamp",
    "line",
    "words",
    "quote",
    "heading",
    "form_word",
    "form_type",
    "form_line",
    "form_line_quote",
    "suggested_type",
    "source_key",
    "fetch_register",
    "promote_model_number",
    "promote_type_basis",
    "type_basis_note",
    "ready",
    "error",
)


def _local(tag):
    if tag.startswith("{"):
        return tag.rsplit("}", 1)[-1]
    return tag


def bare_host(host):
    host = str(host or "").strip()
    if "://" in host:
        host = urllib.parse.urlsplit(host).netloc
    if "@" in host:
        host = host.rsplit("@", 1)[-1]
    host = host.lower()
    if host.startswith("["):
        end = host.find("]")
        if end != -1:
            return host[1:end]
    return host.split(":")[0]


def dangerous_host(host):
    """Private, loopback, link-local, reserved, and metadata hosts are not fetched."""
    host = bare_host(host).rstrip(".")
    if not host:
        return True
    if host in {"localhost", "metadata", "metadata.google.internal"} or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(
        ip.is_private or ip.is_loopback or ip.is_link_local
        or ip.is_reserved or ip.is_multicast or ip.is_unspecified
    )


def sitemap_fetch_blocked(url, hosts):
    """None when url may be fetched. Otherwise a reason, before any request is made."""
    if not http_url(url):
        return "not an http(s) URL"
    if dangerous_host(bare_host(urllib.parse.urlsplit(str(url)).netloc)):
        return "refused: private, link-local, or metadata host"
    if hosts is not None and not host_allowed(url, hosts):
        return "refused: host is not on the brand allowlist"
    return None


def http_url(url):
    return urllib.parse.urlsplit(str(url or "")).scheme in ("http", "https")


def canon_url(url):
    raw = urllib.parse.unquote(str(url or "").strip())
    parts = urllib.parse.urlsplit(raw)
    host = parts.netloc.lower()
    if host.endswith(":80") and parts.scheme.lower() == "http":
        host = host[:-3]
    if host.endswith(":443") and parts.scheme.lower() == "https":
        host = host[:-4]
    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    return urllib.parse.urlunsplit((parts.scheme.lower(), host, path, parts.query, ""))


def host_allowed(url, hosts):
    host = bare_host(urllib.parse.urlsplit(str(url or "")).netloc)
    if not host or host in SKIP_HOSTS or host.endswith(".archive.org"):
        return False
    bases = set()
    for item in hosts or []:
        b = bare_host(item)
        if b.startswith("www."):
            b = b[4:]
        if b and b not in SKIP_HOSTS:
            bases.add(b)
    for base in bases:
        if host == base or host.endswith("." + base):
            return True
    return False


def model_tokens(model_number):
    return [tok.casefold() for tok in _ALNUM.findall(str(model_number or ""))]


def searchable(model_number):
    """A code worth querying: at least two letters/digits, and a digit.

    A digit-free word matches too many slugs. verify_quotes.py uses the same
    idea for a model-code token (a digit, and length once separators are dropped).
    """
    toks = model_tokens(model_number)
    if sum(len(tok) for tok in toks) < 2:
        return False
    return any(ch.isdigit() for tok in toks for ch in tok)


def model_in_url(url, model_number):
    """True when model_number is a slug token of url.

    Case-insensitive. Hyphens and underscores are separators, so U5043-930
    matches /u5043-930 and /u5043930. NV352 does not match NV3520 or XNV352.
    """
    wanted = model_tokens(model_number)
    if sum(len(tok) for tok in wanted) < 2:
        return False
    text = urllib.parse.unquote(str(url or ""))
    parts = urllib.parse.urlsplit(text)
    have = [tok.casefold() for tok in _ALNUM.findall(parts.path + " " + parts.query)]
    if not have:
        return False
    width = len(wanted)
    if width == 1:
        return wanted[0] in have
    for i in range(len(have) - width + 1):
        if have[i:i + width] == wanted:
            return True
    return "".join(wanted) in have


def exact_model_in_line(line, model_number):
    """Exact-case word-boundary match. nv352 does not count as NV352; NV3520 does not either."""
    if model_number is None or str(model_number) == "":
        return False
    pat = r"(?<![A-Za-z0-9])" + re.escape(str(model_number)) + r"(?![A-Za-z0-9])"
    return re.search(pat, str(line)) is not None


def line_word_count(line):
    return len(str(line).split())


def is_unknown(typ):
    return str(typ or "").strip().casefold() in ("", "unknown")


def form_words_in_line(line):
    """(type, word) hits in FORM_WORDS order. The first hit is the suggested type.

    "wet and dry" is listed for both wet_dry and wet_clean. A line that also has a
    wet-clean-only phrase ("hard floor", "floor washer") suggests wet_clean.
    """
    found = []
    text = str(line or "")
    for typ, words in vq.FORM_WORDS.items():
        for word in words:
            if vq.form_word_hit(text, word):
                found.append((typ, word))
                break
    if any(typ == "wet_clean" for typ, _word in found) and any(vq.form_word_hit(text, word) for word in _WET_CLEAN_ONLY):
        found.sort(key=lambda item: (item[0] != "wet_clean",))
    return found


def other_model_in_line(line, model_number, other_codes=(), patterns=()):
    """True when line names a model other than model_number.

    Filed codes use verify_quotes._other_model_in. A letter-led code token such as
    NV353 is also another model, including when the catalog was not loaded.
    NV352-EU is the same model as NV352. 120V and 8 lb are not model codes.
    """
    text = str(line or "")
    own = [str(model_number)] if model_number not in (None, "") else []
    if (other_codes or patterns) and vq._other_model_in(text, own, list(other_codes or []), list(patterns or [])):
        return True
    for match in _OTHER_CODE.finditer(text):
        token = match.group(0)
        if any(vq.same_identity(token, code) for code in own):
            continue
        if vq._code_token(token):
            return True
    return False


def _is_heading(data, line):
    if data is None:
        return False
    return bool(vq.heading_hits(data, line))


def _synth(line):
    return bool(vq._SYNTH.search(line or ""))


def _class_token(blob, name):
    return re.search(
        r"(?i)(?<![A-Za-z0-9-])" + re.escape(name) + r"(?![A-Za-z0-9-])",
        blob or "",
    ) is not None


def _element_reasons(tag, attrs):
    blob = " ".join(attrs.get(key, "") for key in ("class", "id", "role"))
    style = attrs.get("style", "")
    values = " ".join(attrs.values())
    reasons = set()
    if tag in ("nav", "footer"):
        reasons.add(tag)
    if dom_lint.blog_wrapper(attrs):
        reasons.add("blog_wrapper")
    if dom_lint.purchase_bar(tag, attrs):
        reasons.add("nav")
    if dom_lint.product_choice(tag, attrs):
        reasons.add("related")
    if dom_lint.review_container(attrs):
        reasons.add("review")
    if (dom_lint.sku_breadcrumb(attrs) or re.search(r"breadcrumb", blob, re.I)
            or re.search(r"breadcrumb", attrs.get("aria-label", ""), re.I)):
        reasons.add("breadcrumb")
    if re.search(r"breadcrumblist", values, re.I):
        reasons.add("breadcrumb")
    if (vq._GUARD_REGION.search(blob) or dom_lint.RELATED_PRODUCTS.search(blob)
            or re.search(r"slider|swiper|slick", blob, re.I)):
        reasons.add("carousel")
    if re.search(r"you[-_\s]?may[-_\s]?also[-_\s]?like", values, re.I):
        reasons.add("carousel")
    hidden_class = re.search(r"(?i)(?<![a-z0-9])hidden(?![a-z0-9])", blob)
    if attrs.get("aria-hidden", "").lower() == "true" or "hidden" in attrs or "inert" in attrs or hidden_class:
        reasons.add("hidden")
    for name in ("d-none", "sr-only", "hide-mobile"):
        if _class_token(blob, name):
            reasons.add("hidden")
    if re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", style, re.I):
        reasons.add("hidden")
    if tag == "details" and "open" not in attrs:
        reasons.add("hidden")
    if tag in ("template", "dialog"):
        reasons.add("hidden")
    role = attrs.get("role", "").lower()
    ident = attrs.get("id", "")
    if (role in ("tabpanel", "tab") or dom_lint.TAB_PANE.search(blob)
            or re.search(r"tab-panel|tabpanel|tab-pane", blob, re.I) or _class_token(blob, "tab-content")):
        reasons.add("tab")
    if re.match(r"(?i)tab(?:$|[\d_-])", ident):
        reasons.add("tab")
    if re.search(r"faq|accordion", blob, re.I):
        reasons.add("faq")
    if re.search(r"footnote", blob, re.I) or tag == "sup":
        reasons.add("footnote")
    if tag == "table" and re.search(r"compare|comparison", blob, re.I):
        reasons.add("compare")
    return reasons


def _open_context(stack):
    reasons = set()
    for _tag, item_reasons in stack:
        reasons |= item_reasons
    return bool(reasons & _EXCLUDED_REASONS)


class _Annotated(HTMLParser):
    """html_to_text line breaks, plus the region that produced each line.

    Flush points match tools/fetch.py _Text so line numbers stay the ones
    promote.py and verify_quotes.py read. Exclusion is recorded when text is
    written, so a non-block breadcrumb still marks the line it contributes.
    """

    SKIP = {"script", "style", "noscript", "svg", "head"}
    BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "br", "section", "table", "ul", "ol", "dt", "dd"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.skip = 0
        self.td = 0
        self.line = ""
        self.stack = []
        self.table_seq = 0
        self.table_stack = []
        self.buf_excluded = False
        self.buf_table_row = False
        self.buf_table_id = None
        self.capture_title = False
        self.title_buf = ""

    def _note(self):
        if _open_context(self.stack):
            self.buf_excluded = True
        if any(tag == "tr" for tag, _reasons in self.stack):
            self.buf_table_row = True
            if self.table_stack:
                self.buf_table_id = self.table_stack[-1]

    def flush(self):
        text = self.line.strip()
        meta = {
            "excluded": self.buf_excluded or dom_lint.search_echo(text),
            "table_row": self.buf_table_row,
            "table_id": self.buf_table_id,
        }
        self.line = ""
        self.buf_excluded = False
        self.buf_table_row = False
        self.buf_table_id = None
        if text:
            self.out.append((text, meta))

    def handle_starttag(self, tag, attrs):
        mapped = dom_lint.attribute_map(attrs)
        if tag == "title":
            self.capture_title = True
            self.title_buf = ""
        if tag in self.SKIP:
            self.skip += 1
        elif tag in ("td", "th"):
            self.line += "    "
            self.td += 1
        elif tag in self.BLOCK and not self.td:
            self.flush()
        elif self.td:
            self.line += " "
        if tag not in dom_lint.VOID_ELEMENTS:
            self.stack.append((tag, _element_reasons(tag, mapped)))
        if tag == "table":
            self.table_seq += 1
            self.table_stack.append(self.table_seq)

    def handle_endtag(self, tag):
        if tag == "h3" and not self.skip:
            dom_lint.mark_blog_recommendations(self.stack, self.line)
        if tag == "title" and self.capture_title:
            self.capture_title = False
            self.title_buf = ""
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th"):
            self.td = max(0, self.td - 1)
        elif tag in self.BLOCK and not self.td:
            self.flush()
        if tag == "table" and self.table_stack:
            self.table_stack.pop()
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self.capture_title:
            self.title_buf += data
        if self.skip:
            return
        chunk = re.sub(r"\s+", " ", data)
        self.line += chunk
        if chunk.strip():
            self._note()


def annotated_html_lines(data):
    parser = _Annotated()
    parser.feed(data.decode("utf-8", "replace"))
    parser.flush()
    lines, metas = [], []
    for text, meta in parser.out:
        lines.append(text)
        metas.append(meta)
    return lines, metas


def _heads_for(data):
    if not data or data[:4] == b"%PDF":
        return None
    parser = vq._Heads()
    parser.feed(data.decode("utf-8", "replace"))
    parser.close()
    return parser.heads


def _heading_kinds(heads, line):
    if not heads:
        return []
    hits = [kind for kind in vq._HEAD_KINDS if line in heads[kind]]
    match = vq._HEAD_LABEL.match(line or "")
    if match and match.group(1).lower() not in hits:
        hits.append(match.group(1).lower())
    return hits


def _meta_at(metas, number):
    if not metas or number < 1 or number > len(metas):
        return None
    return metas[number - 1]


def line_ineligible(line, meta, model_number, heads, other_codes=(), patterns=()):
    """Regions and headings that must not be ready or consume a --max-lines slot.

    An h1 may be ready. h2–h6, title, and og:title may not. A row in a table
    that names another model anywhere may not. Spec-table and body lines stay eligible.
    """
    if meta and meta.get("excluded"):
        return True
    kinds = set(_heading_kinds(heads, line))
    if kinds & {"h2", "h3", "h4", "h5", "h6"}:
        return True
    if kinds & {"title", "og:title"} and "h1" not in kinds:
        return True
    if meta and meta.get("table_row") and other_model_in_line(line, model_number, other_codes, patterns):
        return True
    return False


def mark_multimodel_tables(lines, metas, model_number, other_codes=(), patterns=()):
    """Drop every row of a table when any row names a different model."""
    if not metas:
        return metas
    bad = set()
    for line, meta in zip(lines, metas):
        if not meta or not meta.get("table_row") or meta.get("table_id") is None:
            continue
        if other_model_in_line(line, model_number, other_codes, patterns):
            bad.add(meta["table_id"])
    if not bad:
        return metas
    marked = []
    for meta in metas:
        meta = dict(meta or {})
        if meta.get("table_row") and meta.get("table_id") in bad:
            meta["excluded"] = True
        marked.append(meta)
    return marked


def first_form_line(lines, model_number, data, metas=None, other_codes=(), patterns=(), heads=None):
    """Earliest short body line with a form word, outside disallowed regions, and not another model."""
    if heads is None and data is not None:
        heads = _heads_for(data)
    for number, line in enumerate(lines, 1):
        if not str(line).strip() or line_word_count(line) > MAX_WORDS:
            continue
        if _synth(line) or exact_model_in_line(line, model_number):
            continue
        meta = _meta_at(metas, number)
        if line_ineligible(line, meta, model_number, heads, other_codes, patterns):
            continue
        if _heading_kinds(heads, line) or _is_heading(data, line):
            continue
        if other_model_in_line(line, model_number, other_codes, patterns):
            continue
        found = form_words_in_line(line)
        if not found:
            continue
        typ, word = found[0]
        return {"line": number, "quote": line, "form_word": word, "form_type": typ, "words": line_word_count(line)}
    return None


def select_quote_lines(lines, model_number, page_type, max_lines=3, data=None, metas=None,
                       other_codes=(), patterns=(), heads=None, *, allow_split=True):
    """Body lines that name model_number in exact case and are at most MAX_WORDS words.

    Excluded regions, h2–h6, title, and og:title lines are skipped and do not
    fill max_lines. An h1 may be a model_number quote. It is not a type_basis
    quote. For type unknown, a form word on the same line (or, failing that, on
    another short line that does not name a different model) is attached.
    Set allow_split=False to skip searching for a separate form line.
    """
    if heads is None and data is not None:
        heads = _heads_for(data)
    form_hit = None
    if allow_split and is_unknown(page_type):
        form_hit = first_form_line(
            lines, model_number, data, metas=metas, other_codes=other_codes, patterns=patterns, heads=heads,
        )
    out = []
    for number, line in enumerate(lines, 1):
        if not str(line).strip() or line_word_count(line) > MAX_WORDS:
            continue
        meta = _meta_at(metas, number)
        if line_ineligible(line, meta, model_number, heads, other_codes, patterns):
            continue
        if _synth(line) or not exact_model_in_line(line, model_number):
            continue
        heading = bool(_heading_kinds(heads, line)) if heads is not None else _is_heading(data, line)
        found = form_words_in_line(line)
        form_type, form_word = (found[0] if found else (None, None))
        hit = {
            "line": number,
            "quote": line,
            "words": line_word_count(line),
            "heading": heading,
            "form_word": None,
            "form_type": None,
            "form_line": None,
            "form_line_quote": None,
            "suggested_type": None,
        }
        same_line_other = other_model_in_line(line, model_number, other_codes, patterns)
        same_line_ok = form_word and not heading and not same_line_other and (
            is_unknown(page_type) or vq.form_word_in(line, page_type)
        )
        if same_line_ok:
            hit["form_word"] = form_word
            hit["form_type"] = form_type
            if is_unknown(page_type):
                hit["suggested_type"] = form_type
        elif is_unknown(page_type) and form_hit and not heading and form_hit["line"] != number:
            hit["form_word"] = form_hit["form_word"]
            hit["form_type"] = form_hit["form_type"]
            hit["form_line"] = form_hit["line"]
            hit["form_line_quote"] = form_hit["quote"]
            hit["suggested_type"] = form_hit["form_type"]
        elif form_word and not is_unknown(page_type):
            # Known type: record a form word on the line even when it is not that type's word.
            hit["form_word"] = form_word
            hit["form_type"] = form_type
        out.append(hit)
        if len(out) >= max_lines:
            break
    return out


def lines_for_document(data, model_number, page_type, max_lines=3, other_codes=(), patterns=(), *, allow_split=True):
    lines = vq.extract_lines(data) if data else []
    metas = None
    if data and data[:4] != b"%PDF":
        annotated, metas = annotated_html_lines(data)
        if annotated != lines:
            # Losing the mapping would turn held regions into candidate lines.
            return []
        metas = mark_multimodel_tables(lines, metas, model_number, other_codes, patterns)
    return select_quote_lines(
        lines, model_number, page_type, max_lines=max_lines, data=data,
        metas=metas, other_codes=other_codes, patterns=patterns, allow_split=allow_split,
    )


# ---------------------------------------------------------------- sitemaps
def sitemap_directives(text):
    out = []
    for match in _SITEMAP_LINE.finditer(text or ""):
        url = match.group(1).strip()
        if url and url not in out:
            out.append(url)
    return out


def seed_sitemaps(hosts, configured, robots_texts):
    """(url, required) seeds. Configured and robots.txt sitemaps are required; /sitemap.xml is a fallback."""
    seeds = []
    seen = set()

    def add(url, required):
        url = str(url or "").strip()
        if not url or url in seen:
            return
        seen.add(url)
        seeds.append((url, required))

    for url in configured or []:
        add(url, True)
    for host in hosts or []:
        for url in sitemap_directives((robots_texts or {}).get(host) or ""):
            add(url, True)
    for host in hosts or []:
        add(f"https://{bare_host(host)}/sitemap.xml", False)
    seeds.sort(key=lambda item: item[0])
    return seeds


def parse_sitemap(body, max_bytes=MAX_SITEMAP_BYTES):
    """Return ('index'|'urlset', [loc, ...]). Gzip and a UTF-8 BOM are accepted.

    A gzipped sitemap is decompressed only up to max_bytes (25 MB by default).
    Raises ValueError when the body is not sitemap XML or is over the cap.
    """
    if not body:
        raise ValueError("empty sitemap")
    if len(body) > max_bytes:
        raise ValueError(f"sitemap exceeds {max_bytes} bytes")
    if body[:2] == b"\x1f\x8b":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as gz:
                out = gz.read(max_bytes + 1)
        except (OSError, EOFError, gzip.BadGzipFile) as exc:
            raise ValueError(f"gzip sitemap ({exc})") from exc
        if len(out) > max_bytes:
            raise ValueError(f"gzipped sitemap exceeds {max_bytes} bytes uncompressed")
        body = out
    if body.startswith(b"\xef\xbb\xbf"):
        body = body[3:]
    body = body.lstrip()
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise ValueError(f"not XML ({exc})") from exc
    kind = "index" if _local(root.tag) == "sitemapindex" else "urlset"
    locs = []
    for el in root.iter():
        if _local(el.tag) != "loc" or not el.text:
            continue
        text = el.text.strip()
        if text:
            locs.append(text)
    return kind, locs


def _is_sitemap_ref(url):
    path = urllib.parse.urlsplit(url).path.casefold()
    return path.endswith(".xml") or path.endswith(".xml.gz")


def _page_url_allowed(url, hosts):
    if not http_url(url) or dangerous_host(bare_host(urllib.parse.urlsplit(str(url)).netloc)):
        return False
    if hosts is not None and not host_allowed(url, hosts):
        return False
    return True


def walk_sitemaps(seeds, get_bytes, max_locs=20000, max_fetches=80, hosts=None):
    """Follow sitemap indexes. seeds are (url, required). Returns (page_urls, errors).

    Every sitemap and sitemap-index URL is checked against hosts (when given)
    and against private/link-local/metadata addresses before it is fetched.
    """
    pages = []
    errors = []
    seen = set()
    state = {"fetches": 0, "truncated": False, "fetch_capped": False}

    def walk(url, required, depth):
        if url in seen or depth > 3:
            return
        seen.add(url)
        blocked = sitemap_fetch_blocked(url, hosts)
        if blocked:
            errors.append({"where": "sitemap", "url": url, "error": blocked})
            return
        if state["fetches"] >= max_fetches:
            if required and not state["fetch_capped"]:
                errors.append({"where": "sitemap", "url": url, "error": f"stopped after {max_fetches} sitemap fetches"})
                state["fetch_capped"] = True
            return
        state["fetches"] += 1
        status, body, err = get_bytes(url)
        if status != 200 or not body:
            if required:
                errors.append({"where": "sitemap", "url": url, "error": err or f"HTTP {status}"})
            return
        try:
            kind, locs = parse_sitemap(body)
        except ValueError as exc:
            if required:
                errors.append({"where": "sitemap", "url": url, "error": str(exc)})
            return
        for loc in locs:
            absu = urllib.parse.urljoin(url, loc)
            if kind == "index" or _is_sitemap_ref(absu):
                walk(absu, True, depth + 1)
                continue
            if not _page_url_allowed(absu, hosts):
                continue
            if len(pages) >= max_locs:
                if not state["truncated"]:
                    errors.append({"where": "sitemap", "url": url, "error": f"stopped after {max_locs} page URLs"})
                    state["truncated"] = True
                continue
            pages.append(absu)

    for url, required in seeds:
        walk(url, required, 0)
    return pages, errors


def dedupe_urls(urls):
    best = {}
    for url in urls:
        if not http_url(url):
            continue
        key = canon_url(url)
        prev = best.get(key)
        if prev is None:
            best[key] = url
            continue
        prev_https = prev.startswith("https://")
        url_https = url.startswith("https://")
        if url_https and not prev_https:
            best[key] = url
        elif url_https == prev_https and len(url) < len(prev):
            best[key] = url
    return [best[key] for key in sorted(best)]


# ---------------------------------------------------------------- CDX
def model_cdx_regex(model_number, bounded=True):
    tokens = model_tokens(model_number)
    if not searchable(model_number):
        return None
    if len(tokens) == 1:
        body = re.escape(tokens[0])
    else:
        seq = r"[^A-Za-z0-9]+".join(re.escape(tok) for tok in tokens)
        squash = re.escape("".join(tokens))
        body = f"(?:{seq}|{squash})"
    if not bounded:
        return body
    return f"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])"


def cdx_original_filter(model_numbers, bounded=True):
    parts = []
    for number in model_numbers:
        rx = model_cdx_regex(number, bounded=bounded)
        if rx:
            parts.append(rx)
    if not parts:
        return None
    return "(?i)(?:" + "|".join(parts) + ")"


def chunk_models(model_numbers, max_len=1500):
    chunks, cur = [], []
    for number in model_numbers:
        if not searchable(number):
            continue
        trial = cur + [number]
        pat = cdx_original_filter(trial, bounded=True) or ""
        if cur and len(pat) > max_len:
            chunks.append(cur)
            cur = [number]
        else:
            cur = trial
    if cur:
        chunks.append(cur)
    return chunks


def cdx_request_url(domain, pattern, limit):
    query = urllib.parse.urlencode([
        ("url", domain),
        ("matchType", "domain"),
        ("output", "json"),
        ("fl", "timestamp,original,statuscode"),
        ("filter", "statuscode:200"),
        ("filter", "original:" + pattern),
        ("collapse", "urlkey"),
        ("limit", str(int(limit))),
    ])
    return CDX_ENDPOINT + "?" + query


def cdx_request_urls(domain, model_numbers, limit, bounded=True):
    urls = []
    for chunk in chunk_models(model_numbers):
        pat = cdx_original_filter(chunk, bounded=bounded)
        if pat:
            urls.append(cdx_request_url(domain, pat, limit))
    return urls


def cdx_domains(hosts):
    out = []
    for host in hosts or []:
        bare = bare_host(host)
        if bare.startswith("www."):
            bare = bare[4:]
        if not bare or bare in SKIP_HOSTS or bare.endswith(".archive.org"):
            continue
        if bare not in out:
            out.append(bare)
    return sorted(out)


def parse_cdx(body):
    """CDX JSON rows as {timestamp, original, status}. The header row is dropped.

    Raises ValueError when the body is not a CDX JSON array.
    """
    if not body:
        return []
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    text = body.decode("utf-8", "replace").strip()
    if not text or text == "[]":
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"not CDX JSON ({exc})") from exc
    if isinstance(data, dict):
        raise ValueError(data.get("message") or "CDX error object")
    if not isinstance(data, list):
        raise ValueError("CDX JSON is not a list")
    if not data:
        return []
    header = ["timestamp", "original", "statuscode"]
    start = 0
    if isinstance(data[0], list) and data[0] and str(data[0][0]) == "timestamp":
        header = [str(col) for col in data[0]]
        start = 1
    index = {name: i for i, name in enumerate(header)}
    rows = []
    for rec in data[start:]:
        if not isinstance(rec, list):
            continue

        def col(name, rec=rec):
            i = index.get(name)
            if i is None or i >= len(rec) or rec[i] is None:
                return ""
            return str(rec[i]).strip()

        rows.append({
            "timestamp": col("timestamp"),
            "original": col("original"),
            "status": col("statuscode") or col("status"),
        })
    return rows


def format_cdx_id_url(timestamp, original, status):
    """https://web.archive.org/web/<14-digit-timestamp>id_/<original> for HTTP 200 only."""
    ts = str(timestamp or "").strip()
    original = str(original or "").strip()
    code = str(status or "").strip()
    if code != "200":
        return None
    if not _TS14.fullmatch(ts):
        return None
    if not original.startswith(("http://", "https://")):
        return None
    if any(ch in original for ch in " \n\r\t"):
        return None
    return f"https://web.archive.org/web/{ts}id_/{original}"


def cdx_id_urls(body):
    out = []
    for row in parse_cdx(body):
        url = format_cdx_id_url(row["timestamp"], row["original"], row["status"])
        if url:
            out.append(url)
    return out


def cdx_fetch(domain, model_numbers, limit, get_bytes):
    rows, errors = [], []
    for chunk in chunk_models(model_numbers):
        pat = cdx_original_filter(chunk, bounded=True)
        url = cdx_request_url(domain, pat, limit)
        status, body, err = get_bytes(url)
        if status == 400:
            pat = cdx_original_filter(chunk, bounded=False)
            url = cdx_request_url(domain, pat, limit)
            status, body, err = get_bytes(url)
        if err or status != 200:
            errors.append({"where": "cdx", "url": url, "error": err or f"HTTP {status}"})
            continue
        try:
            rows.extend(parse_cdx(body))
        except ValueError as exc:
            errors.append({"where": "cdx", "url": url, "error": str(exc)})
    return rows, errors


def via_label(vias):
    return "+".join(name for name in ("sitemap", "cdx") if name in vias)


def match_candidates(model, hosts, page_urls, cdx_rows, max_per_model):
    """Sitemap and CDX hits for one model, stable order, capped by max_per_model.

    URLs seen from both sources come first, then CDX-only, then sitemap-only.
    Within a group the OEM URL is sorted case-insensitively. The CDX capture
    kept for a URL is the latest 14-digit HTTP 200 timestamp.
    """
    if not searchable(model.get("model_number")):
        return []
    found = {}

    def slot(url):
        key = canon_url(url)
        rec = found.get(key)
        if rec is None:
            rec = {
                "url": url,
                "cdx_original": None,
                "timestamp": None,
                "archive_url": None,
                "vias": [],
            }
            found[key] = rec
        return rec

    number = model["model_number"]
    for url in page_urls:
        if not host_allowed(url, hosts) or not model_in_url(url, number):
            continue
        rec = slot(url)
        if "sitemap" not in rec["vias"]:
            rec["vias"].append("sitemap")
    for row in cdx_rows or []:
        original = str(row.get("original") or "").strip()
        archive = format_cdx_id_url(row.get("timestamp"), original, row.get("status"))
        if not archive or not host_allowed(original, hosts) or not model_in_url(original, number):
            continue
        rec = slot(original)
        if "cdx" not in rec["vias"]:
            rec["vias"].append("cdx")
        ts = str(row.get("timestamp") or "").strip()
        if rec["timestamp"] is None or ts > rec["timestamp"]:
            rec["timestamp"] = ts
            rec["cdx_original"] = original
            rec["url"] = original
            rec["archive_url"] = archive
    rows = []
    for rec in found.values():
        rec["via"] = via_label(rec["vias"])
        rows.append(rec)
    rows.sort(key=lambda rec: ({"sitemap+cdx": 0, "cdx": 1, "sitemap": 2}.get(rec["via"], 9), rec["url"].casefold()))
    return rows[:max_per_model]


# ---------------------------------------------------------------- report rows
def suggest_source_key(brand, url):
    path = urllib.parse.unquote(urllib.parse.urlsplit(str(url or "")).path)
    slug = re.sub(r"[^a-z0-9]+", "-", path.casefold()).strip("-")
    slug = (slug[:48].strip("-") or "page")
    key = re.sub(r"-{2,}", "-", f"{brand}-bulk-{slug}").strip("-")
    return key[:80]


def source_type_for(url):
    path = urllib.parse.unquote(urllib.parse.urlsplit(str(url or "")).path).casefold()
    if path.endswith(".pdf"):
        return "oem_manual"
    return "oem_web"


def _cmd(argv):
    return " ".join(shlex.quote(str(part)) for part in argv)


def fetch_command(source, url, title, kind):
    return _cmd(["python3", "tools/fetch.py", source, url, kind, title])


def promote_command(page, field, source, line, form_line=None):
    argv = ["python3", "tools/promote.py", "--page", page, "--field", field, "--source", source, "--line", str(line)]
    if form_line is not None:
        argv.extend(["--form-line", str(form_line)])
    return _cmd(argv)


def base_row(model, rec):
    target = rec.get("archive_url") or rec["url"]
    title = model.get("name") or f"{model['brand']} {model['model_number']}"
    key = suggest_source_key(model["brand"], rec["url"])
    row = {field: None for field in FIELDS}
    row.update({
        "brand": model["brand"],
        "page": model["id"],
        "model_number": model["model_number"],
        "type": model.get("type") or "unknown",
        "via": rec["via"],
        "url": rec["url"],
        "archive_url": rec.get("archive_url"),
        "timestamp": rec.get("timestamp"),
        "source_key": key,
        "fetch_register": fetch_command(key, target, title, source_type_for(rec["url"])),
        "ready": False,
    })
    return row


def materialize(model, rec, fetch, get_bytes, max_lines, other_codes=(), patterns=()):
    if not fetch:
        return [base_row(model, rec)]
    target = rec.get("archive_url") or rec["url"]
    status, body, err = get_bytes(target)
    if err or status != 200 or not body:
        row = base_row(model, rec)
        row["error"] = err or f"HTTP {status}"
        return [row]
    try:
        hits = lines_for_document(
            body, model["model_number"], model.get("type"), max_lines,
            other_codes=other_codes, patterns=patterns,
        )
    except SystemExit as exc:
        row = base_row(model, rec)
        row["error"] = str(exc)
        return [row]
    if not hits:
        row = base_row(model, rec)
        row["error"] = (
            f"no line of <={MAX_WORDS} words names {model['model_number']} in exact case on a word boundary"
        )
        return [row]
    out = []
    for hit in hits:
        row = base_row(model, rec)
        for key in ("line", "words", "quote", "heading", "form_word", "form_type", "form_line", "form_line_quote", "suggested_type"):
            row[key] = hit[key]
        row["ready"] = True
        row["promote_model_number"] = promote_command(model["id"], "model_number", row["source_key"], hit["line"])
        if hit["suggested_type"] and not hit["heading"]:
            row["promote_type_basis"] = promote_command(
                model["id"], "type_basis", row["source_key"], hit["line"], hit["form_line"]
            )
            row["type_basis_note"] = (
                "Set the page type to suggested_type before verify_quotes.py will accept this "
                "type_basis. A --form-line quote also needs a single-model document."
            )
        out.append(row)
    return out


# ---------------------------------------------------------------- disk
def assert_output_allowed(path, root):
    if not path:
        return
    root_real = os.path.realpath(root)
    dest = os.path.realpath(path)
    data = os.path.realpath(os.path.join(root_real, "data"))
    try:
        inside = os.path.commonpath([dest, data]) == data
    except ValueError:
        inside = False
    if inside:
        raise SystemExit("refused: --output is under data/ ; this tool does not modify data/")


def load_crawl_brands(root):
    path = os.path.join(root, "tools", "crawl_brands.yaml")
    with open(path, encoding="utf-8") as handle:
        doc = yaml.safe_load(handle) or {}
    if not isinstance(doc, dict):
        raise SystemExit("tools/crawl_brands.yaml is not a mapping")
    return doc


def official_hosts(cfg):
    hosts = []
    for item in (cfg or {}).get("hosts") or []:
        host = bare_host(item)
        if not host or host in SKIP_HOSTS or host.endswith(".archive.org"):
            continue
        if host not in hosts:
            hosts.append(host)
    return hosts


def configured_sitemaps(cfg):
    out = []
    for url in (cfg or {}).get("sitemaps") or []:
        text = str(url or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def load_tier_c(root, brand, limit, offset, model_filter):
    """First `limit` tier C pages in filename order, after skipping `offset` tier C pages."""
    if not _BRAND.fullmatch(brand or ""):
        raise SystemExit(f"refused: brand slug {brand!r} is not lowercase letters, digits, and hyphens")
    directory = os.path.join(root, "data", "models", brand)
    if not os.path.isdir(directory):
        raise SystemExit(f"no data/models/{brand}")
    found, skipped, errors = [], 0, []
    for name in sorted(os.listdir(directory)):
        if not name.endswith((".yaml", ".yml")):
            continue
        path = os.path.join(directory, name)
        try:
            with open(path, encoding="utf-8") as handle:
                doc = yaml.safe_load(handle)
        except yaml.YAMLError as exc:
            errors.append({"where": "model", "brand": brand, "url": None, "error": f"{name}: {exc}"})
            continue
        if not isinstance(doc, dict) or doc.get("kind") != "model":
            continue
        if str(doc.get("tier") or "").strip() != "C":
            continue
        number = (doc.get("model_number") or {}).get("v") if isinstance(doc.get("model_number"), dict) else None
        if number is None or str(number).strip() == "":
            continue
        number = str(number)
        if model_filter is not None and number != model_filter:
            continue
        if skipped < offset:
            skipped += 1
            continue
        found.append({
            "id": doc.get("id") or os.path.splitext(name)[0],
            "brand": brand,
            "model_number": number,
            "type": doc.get("type") or "unknown",
            "name": doc.get("name") or "",
            "path": os.path.relpath(path, root),
        })
        if len(found) >= limit:
            break
    return found, errors


# ---------------------------------------------------------------- HTTP
def _retry_after(headers):
    if not headers:
        return None
    raw = headers.get("Retry-After") or headers.get("retry-after")
    if raw is None:
        return None
    text = str(raw).strip()
    if text.isdigit():
        return float(text)
    return None


class _RedirectCheck(urllib.request.HTTPRedirectHandler):
    """Refuse a redirect hop that fails the host allowlist or the SSRF block."""

    def __init__(self, check):
        super().__init__()
        self._check = check

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if self._check:
            self._check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def decompress_encoded(body, headers, max_bytes=MAX_SITEMAP_BYTES):
    """Decompress a Content-Encoding: gzip body, or a gzip-magic body, up to max_bytes."""
    if not body:
        return body or b""
    encoding = ""
    if headers:
        encoding = (headers.get("Content-Encoding") or headers.get("content-encoding") or "").lower()
    gzip_encoding = "gzip" in encoding
    gzip_magic = body[:2] == b"\x1f\x8b"
    if not gzip_encoding and not gzip_magic:
        return body
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as handle:
            out = handle.read(max_bytes + 1)
    except (OSError, EOFError, gzip.BadGzipFile) as exc:
        raise ValueError(f"gzip body ({exc})") from exc
    if len(out) > max_bytes:
        raise ValueError(f"gzip exceeds {max_bytes} bytes uncompressed")
    return out


def urlopen_checked(url, timeout, hosts=None):
    """GET url. Redirect targets are re-checked. Gzip bodies are capped at 25 MB.

    Returns (status, body, headers, error). error is set when a redirect or the
    gzip cap refuses the response. The request URL itself is the caller's choice.
    """

    def check(target):
        reason = sitemap_fetch_blocked(target, hosts)
        if reason:
            raise urllib.error.URLError(reason)

    opener = urllib.request.build_opener(_RedirectCheck(check))
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Encoding": "gzip",
    })
    try:
        with opener.open(req, timeout=timeout) as response:
            body, status, headers = response.read(), response.status, dict(response.headers)
            final = response.geturl()
    except urllib.error.HTTPError as exc:
        body, status, headers = exc.read() or b"", exc.code, dict(exc.headers or {})
        final = exc.geturl() if hasattr(exc, "geturl") else url
    except urllib.error.URLError as exc:
        return 0, b"", {}, str(getattr(exc, "reason", exc))
    if bare_host(urllib.parse.urlsplit(str(final)).netloc) != bare_host(urllib.parse.urlsplit(str(url)).netloc):
        reason = sitemap_fetch_blocked(final, hosts)
        if reason:
            return 0, b"", headers, reason
    try:
        body = decompress_encoded(body, headers)
    except ValueError as exc:
        return 0, b"", headers, str(exc)
    return status, body or b"", headers, None


class PoliteClient:
    """GET with a per-host gap, a timeout, and retries on 429 / 5xx / network errors.

    HTTP 200 bodies are cached under cache_dir when that directory is set.
    opener(url, timeout) -> (status, body, headers) is the seam unit tests use.
    """

    def __init__(self, delay=2.0, timeout=45, retries=3, sleep=time.sleep, now=time.monotonic,
                 opener=None, cache_dir=None):
        self.delay = float(delay)
        self.timeout = timeout
        self.retries = retries
        self.sleep = sleep
        self.now = now
        self.opener = opener or self._urlopen
        self.cache_dir = cache_dir
        self._last = {}

    def _pause(self, host, extra):
        need = max(self.delay, extra or 0.0)
        last = self._last.get(host)
        if last is None:
            if extra:
                self.sleep(extra)
            return
        remain = need - (self.now() - last)
        if remain > 0:
            self.sleep(remain)

    def _cache_paths(self, url):
        name = hashlib.sha1(url.encode("utf-8")).hexdigest()
        return (
            os.path.join(self.cache_dir, name + ".body"),
            os.path.join(self.cache_dir, name + ".json"),
        )

    def _read_cache(self, url):
        if not self.cache_dir:
            return None
        body_path, meta_path = self._cache_paths(url)
        if not (os.path.isfile(body_path) and os.path.isfile(meta_path)):
            return None
        try:
            meta = json.loads(open(meta_path, encoding="utf-8").read())
        except (OSError, ValueError):
            return None
        if int(meta.get("status") or 0) != 200:
            return None
        with open(body_path, "rb") as handle:
            return 200, handle.read(), None

    def _write_cache(self, url, body):
        if not self.cache_dir:
            return
        os.makedirs(self.cache_dir, exist_ok=True)
        body_path, meta_path = self._cache_paths(url)
        with open(body_path, "wb") as handle:
            handle.write(body)
        with open(meta_path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"url": url, "status": 200}))

    def get(self, url):
        cached = self._read_cache(url)
        if cached is not None:
            return cached
        host = bare_host(urllib.parse.urlsplit(url).netloc) or url
        err = None
        status, body, headers = 0, b"", {}
        extra = 0.0
        for attempt in range(self.retries + 1):
            self._pause(host, extra)
            extra = 0.0
            try:
                status, body, headers = self.opener(url, self.timeout)
                err = None
            except Exception as exc:
                status, body, headers, err = 599, b"", {}, str(exc)
            self._last[host] = self.now()
            if status and 0 < status < 500 and status != 429:
                if status == 200 and body is not None:
                    self._write_cache(url, body)
                return status, body or b"", None
            if attempt >= self.retries:
                return status or 0, body or b"", err or f"HTTP {status}"
            ra = _retry_after(headers)
            extra = ra if ra is not None else min(self.delay * (2 ** attempt), 120.0)
        return status or 0, body or b"", err or f"HTTP {status}"

    def _urlopen(self, url, timeout):
        status, body, headers, err = urlopen_checked(url, timeout, hosts=None)
        if err:
            raise urllib.error.URLError(err)
        return status, body, headers


def crawler_get(crawler, url, hosts=None):
    try:
        meta, body = crawler.get(url)
    except crawl.HostBlocked as exc:
        return 0, b"", str(exc)
    except crawl.Disallowed as exc:
        return 0, b"", str(exc)
    status = int((meta or {}).get("status") or 0)
    final = (meta or {}).get("final_url") or url
    if bare_host(urllib.parse.urlsplit(str(final)).netloc) != bare_host(urllib.parse.urlsplit(str(url)).netloc):
        blocked = sitemap_fetch_blocked(final, hosts)
        if blocked:
            return 0, b"", blocked
    if dangerous_host(bare_host(urllib.parse.urlsplit(str(final)).netloc)):
        return 0, b"", sitemap_fetch_blocked(final, hosts) or "refused: private, link-local, or metadata host"
    if status == 599:
        return 0, b"", (body.decode("utf-8", "replace")[:300] if body else "HTTP 599")
    return status, body or b"", None


def make_getter(root=None):
    root = root or ROOT
    crawler = crawl.Crawler()
    state = {"hosts": None}

    def check_target(target):
        reason = sitemap_fetch_blocked(target, state["hosts"])
        if reason:
            raise urllib.error.URLError(reason)

    crawler.redirect_check = check_target
    polite = PoliteClient(cache_dir=os.path.join(root, "cache", "bulk-match"))

    def get_bytes(url):
        host = bare_host(urllib.parse.urlsplit(url).netloc)
        if host in SKIP_HOSTS or host.endswith(".archive.org"):
            return polite.get(url)
        return crawler_get(crawler, url, hosts=state["hosts"])

    def set_hosts(hosts):
        state["hosts"] = list(hosts or [])

    get_bytes.set_hosts = set_hosts
    return get_bytes


# ---------------------------------------------------------------- scan
def discover_pages(hosts, sitemaps, get_bytes, log, max_locs, max_fetches):
    robots = {}
    errors = []
    for host in hosts:
        url = f"https://{bare_host(host)}/robots.txt"
        status, body, err = get_bytes(url)
        if err:
            errors.append({"where": "robots", "url": url, "error": err})
        robots[host] = body.decode("utf-8", "replace") if status == 200 and body else ""
    seeds = seed_sitemaps(hosts, sitemaps, robots)
    pages, sm_errors = walk_sitemaps(seeds, get_bytes, max_locs=max_locs, max_fetches=max_fetches, hosts=hosts)
    errors.extend(sm_errors)
    pages = dedupe_urls(pages)
    log(f"  sitemap seeds {len(seeds)}, page URLs {len(pages)}")
    return pages, errors


def _brand_catalog(root, brand):
    """Filed codes for brand, loaded once so a form line matches verify_quotes.py."""
    if not root:
        return {}
    return vq.load_brand_catalog(root, brand=brand)


def _model_codes(catalog, brand, model):
    doc = {"id": model["id"], "brand": brand, "model_number": {"v": model["model_number"]}}
    others = vq.other_brand_codes(doc, catalog)
    brand_codes = [code for _pid, code in (catalog or {}).get(brand, [])]
    return others, vq.brand_code_patterns(brand_codes)


def run(jobs, get_bytes, fetch, limit, offset, max_per_model, max_lines, cdx_limit, log,
        max_locs=20000, max_fetches=80, root=None):
    candidates = []
    errors = []
    models_out = []
    hosts_out = {}
    for brand, models, hosts, sitemaps, load_errors in jobs:
        setter = getattr(get_bytes, "set_hosts", None)
        if setter:
            setter(hosts)
        hosts_out[brand] = list(hosts)
        errors.extend(load_errors)
        models_out.extend(models)
        catalog = _brand_catalog(root, brand) if fetch else {}
        log(f"{brand}: {len(models)} tier C model(s); hosts {', '.join(hosts)}")
        for model in models:
            if searchable(model["model_number"]):
                continue
            errors.append({
                "where": "model",
                "brand": brand,
                "url": None,
                "error": (
                    f"{model['id']}: model number {model['model_number']!r} is not searched "
                    "(needs a digit and at least 2 letters or digits)"
                ),
            })
        wanted = [model["model_number"] for model in models if searchable(model["model_number"])]
        if not wanted:
            log("  no searchable model numbers")
            continue
        pages, page_errors = discover_pages(hosts, sitemaps, get_bytes, log, max_locs, max_fetches)
        for err in page_errors:
            err["brand"] = brand
            errors.append(err)
        cdx_rows = []
        for domain in cdx_domains(hosts):
            rows, cdx_errors = cdx_fetch(domain, wanted, cdx_limit, get_bytes)
            cdx_rows.extend(rows)
            for err in cdx_errors:
                err["brand"] = brand
                errors.append(err)
            log(f"  cdx {domain}: {len(rows)} row(s)")
        for model in models:
            if not searchable(model["model_number"]):
                continue
            others, patterns = _model_codes(catalog, brand, model)
            for rec in match_candidates(model, hosts, pages, cdx_rows, max_per_model):
                candidates.extend(materialize(
                    model, rec, fetch, get_bytes, max_lines, other_codes=others, patterns=patterns,
                ))
    candidates.sort(key=lambda row: (row["brand"], row["page"], row["url"] or "", row["line"] or 0, row["via"] or ""))
    errors.sort(key=lambda err: (err.get("where") or "", err.get("brand") or "", err.get("url") or "", err.get("error") or ""))
    return {
        "tool": "tools/bulk_match_tier_c.py",
        "brands": [job[0] for job in jobs],
        "limit_per_brand": limit,
        "offset": offset,
        "fetch": bool(fetch),
        "brand_hosts": hosts_out,
        "models_scanned": len(models_out),
        "models": [
            {"brand": model["brand"], "page": model["id"], "model_number": model["model_number"], "type": model["type"]}
            for model in models_out
        ],
        "candidates": candidates,
        "errors": errors,
    }


def render_json(report):
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def _tsv_cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def render_tsv(report):
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(FIELDS)
    for row in report["candidates"]:
        writer.writerow([_tsv_cell(row.get(field)) for field in FIELDS])
    return buf.getvalue()


def render(report, fmt):
    if fmt == "tsv":
        return render_tsv(report)
    return render_json(report)


def _dedupe(items):
    out = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="bulk_match_tier_c.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--brand", action="append", default=[], metavar="BRAND", help="brand slug; repeatable")
    parser.add_argument("--brands", nargs="+", default=[], metavar="BRAND", help="one or more brand slugs")
    parser.add_argument("--limit", type=int, required=True, help="max Tier C pages per brand, in filename order")
    parser.add_argument("--offset", type=int, default=0, help="skip this many Tier C pages per brand before --limit (default 0)")
    parser.add_argument("--model", help="only pages whose model_number value equals this string")
    parser.add_argument("--fetch", action="store_true", help="download candidates and extract promote.py quote lines")
    parser.add_argument("--format", choices=("json", "tsv"), default="json", help="json envelope (default) or a TSV candidate table")
    parser.add_argument("--output", help="write the report here instead of stdout; paths under data/ are refused")
    parser.add_argument("--max-per-model", type=int, default=5, help="max OEM URLs kept per model (default 5)")
    parser.add_argument("--max-lines", type=int, default=3, help="max quote lines kept per URL when --fetch is set (default 3)")
    parser.add_argument("--cdx-limit", type=int, default=100, help="CDX row limit per domain query (default 100)")
    return parser.parse_args(argv), parser


def main(argv=None):
    args, parser = parse_args(argv)
    brands = _dedupe(list(args.brand or []) + list(args.brands or []))
    if not brands:
        parser.error("pass --brand or --brands")
    if args.limit < 1:
        parser.error("--limit must be >= 1")
    if args.offset < 0:
        parser.error("--offset must be >= 0")
    if args.max_per_model < 1 or args.max_lines < 1 or args.cdx_limit < 1:
        parser.error("--max-per-model, --max-lines, and --cdx-limit must be >= 1")
    assert_output_allowed(args.output, ROOT)
    cfg = load_crawl_brands(ROOT)
    problems = []
    jobs = []
    for brand in brands:
        if not _BRAND.fullmatch(brand):
            problems.append(f"{brand}: brand slug must be lowercase letters, digits, and hyphens")
            continue
        entry = cfg.get(brand)
        if not isinstance(entry, dict):
            problems.append(f"{brand}: no entry in tools/crawl_brands.yaml")
            continue
        hosts = official_hosts(entry)
        if not hosts:
            problems.append(f"{brand}: no OEM hosts in tools/crawl_brands.yaml")
            continue
        try:
            models, load_errors = load_tier_c(ROOT, brand, args.limit, args.offset, args.model)
        except SystemExit as exc:
            problems.append(str(exc))
            continue
        jobs.append((brand, models, hosts, configured_sitemaps(entry), load_errors))
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1

    def log(msg):
        print(msg, file=sys.stderr, flush=True)

    report = run(
        jobs, make_getter(ROOT), args.fetch, args.limit, args.offset,
        args.max_per_model, args.max_lines, args.cdx_limit, log, root=ROOT,
    )
    text = render(report, args.format)
    if args.format == "tsv" and report["errors"]:
        for err in report["errors"]:
            log(f"error\t{err.get('brand') or ''}\t{err.get('where') or ''}\t{err.get('url') or ''}\t{err.get('error') or ''}")
    log(f"candidates {len(report['candidates'])}  errors {len(report['errors'])}")
    if args.output:
        parent = os.path.dirname(os.path.abspath(args.output))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
