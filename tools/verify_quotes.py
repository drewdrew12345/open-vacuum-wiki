#!/usr/bin/env python3
"""Fail a pull request whose model or family pages quote something the registered bytes do not say.

Scope is model and family pages changed against the merge-base with main, plus the source registry
(main's entries, plus appended keys only, and every appended key cited by a page). Evidence bytes
are `$EVIDENCE_DIR/by-sha256/<sha256>` (the workflow sets EVIDENCE_DIR to the store on the
self-hosted runner). HTML is extracted with tools/fetch.py `html_to_text`; PDF with
`pdftotext -layout`. A quote must equal one full extracted line. Nothing is trimmed or collapsed
beyond what those extractors already do. A sources-list key that main already listed, and that
no claim on the page quotes, is provenance: missing bytes are not a failure. A key this pull
request adds still needs its bytes, and a claim that quotes a key still needs its bytes. That
list is the same page's sources at `git merge-base HEAD origin/main` (or `main`). If the
merge-base cannot be resolved, the check exits with an error. A missing base blob, a worktree
file, and an environment variable do not grant the exemption.

  python3 tools/verify_quotes.py            # exit 1 on any failure; one TSV line each
  python3 tools/verify_quotes.py --drop-failing
  python3 tools/verify_quotes.py --strict-dom
  python3 tools/verify_quotes.py --selftest

--drop-failing restores each failing page and that page's family file to the merge-base bytes
(deletes them when main does not have them) and then deletes appended source keys that nothing cites.

A new or changed quote is checked against the HTML around the extracted line.
Hidden elements (hidden, inline display:none or visibility:hidden, class hide or pf-hide, aria-hidden="true"),
carousels and sliders (swiper-wrapper, swiper-slide, embla-carousel, slick-slide),
FAQ and tab containers (faq, ndev-faq, product-tabs, gf_restabs), customer reviews, breadcrumbs,
the document title, nav, and comparison blocks (id compareHtml, or a class or id
of compare) are rejected. h2–h6 are rejected. An h1 or a spec table is accepted
only when the source is the model's own OEM product page (oem_web or
mfr_product_page_auto) or official OEM manual (oem_manual) and the document
passes the one-model guard. A quote the merge-base page already carried, with
the same text, source, and loc, is not re-checked. --strict-dom checks those
too. A PDF loc of `line N` must be that 1-based pdftotext line. The neighboring
line is an off-by-one failure. `lines N and M` is a split type_basis loc, not
`line N`.

A spec line without its model code may use a reviewed shared rating (shared-ratings.yaml)
or a single-model document. In the latter case the title or first header lines name this
page’s exact model code and no other model
code from the same brand appears anywhere in the document, and the line is a full extracted line
that is not a heading. The type_basis heading rule does not apply to a model_number
quote, because pages that already pass quote a model line from a heading. A new quote
from h2–h6 is still rejected by the DOM preflight. Another model code includes a token that matches the brand's
model-code pattern even when that code has no page, unless it is this page's code or one of its aliases.
A model-code token is the brand prefix, an optional hyphen or plus, any alphanumeric run that
contains a digit, then an optional / or - suffix (VC-U314V, VC-RL50V/RA50V, VC7000). A single-line type_basis
still needs the model code and a form word on that one line. A split type_basis
records `lines N and M`: line N is the stored quote and carries the bounded model
code, line M carries the form word. Both are exact full non-heading lines of at
most 40 words from the same document. The document must pass the single-model
guard, and the form-word line must name no other model. For HTML both cited
lines must pass the DOM checks at their specified positions.

A type_basis may also rest on the maker's own title (the maintainer approved this on 2026-12-29).
`line N and title` stores body line N, which lists the exact model code, and reads the
type from the document's title, og:title, single h1 or PDF Title. `v` is the type phrase
as the title prints it. The source must be the maker's. The title must name exactly one
machine type, and must not be about parts or supplies. When the title fits two types, loc
is `line N, title and line M`, and line M must settle which one it is. When the title
names another model of the brand and not this one, line N must list both codes, as a
"supports the following models" line does. A code on its own in a related-products or
similar-models row does not count.

The title of the maker's own product page may also name the model by itself. `page title`
stores one of the page's titles (the same four kinds) as the quote. That title must print this
page's exact model number and name exactly one machine type. No title on the page may name another
model, and the model number may not go on into a longer name ("SL18115P-4H", "X9 Pro" for the X9).
A model name without a digit must open the title, after the brand. `page title and line M` settles
a title that fits two types. This is the same title a store record gives, so it needs no body line.

A PDF Title whose first token is this page's model code counts as that one model. Later
slash-separated segments are a path, not other model tokens
(`SBAN0 41/USA/ClassicC1/Turbo Team/P/LOWE`). An alias is evidenced on a line that contains
both the alias and the model code, or when the alias is the page's primary heading (the main
h1, or the product title when the page has no h1) and the model code is on the Item# or model
line directly beneath it. That line is the next non-blank block within three blocks, with no
intervening heading, text, or guarded region; whitespace-only blocks may sit in between.
A heading or Item#/model line inside a guarded region does not count. An ancestor is guarded
when its class, id, or data-* name or value matches carousel, also-viewed, alsoViewed,
related, recommend, product-card, listing-card, or sponsored, or when it has a data-carousel
attribute. A name such as data-related-products, data-also-viewed, data-recommendations, or
data-carousel-item is guarded.
A primary heading that names more than one model does not count. check_page accepts an alias
on this evidence. It did not check aliases before, so the failure applies only to an alias
that is added or whose value, source, or quote changed relative to the merge-base page.
A page whose only change is marking values doubtful (see downgrade_only) is not re-checked, with or
without --strict-dom. It adds no quote, value or source, and it only withdraws confidence.
A model page may correct a type that main has when it adds a type_basis for the new type and that
claim passes every rule above. A family page may follow when every model it lists has the new type
and at least one of them has such a type_basis. The subtype stays locked, except that a
corrected page drops a subtype the new type does not allow. It cannot swap in another one.
Same-line evidence is unchanged. Single-model spec lines are a separate path. validate.py
and add_model still only require the alias text inside its own quote, which a heading quote
already satisfies.
"""
import functools, hashlib, json, os, re, shutil, subprocess, sys, tempfile
from html.parser import HTMLParser
import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources
import device_lists
import dom_lint
import accessory_cards
import supply_rows
import box_list
import attribute_rows
import fit_cards
import manual_models
import model_lists
import name_lists
import irobot_articles
import page_answers
import part_pages
import spec_rows
import product_data
import series_lists
import shared_ratings
import store_records
from fetch import html_to_text
from subtypes import SUBTYPES

# A form word is the maker's noun for that machine type. Headings and synthesized labels never count.
FORM_WORDS = {
    "ash_vacuum": ["ash vacuum"],
    "canister": ["canister", "cylinder", "cylindrique", "traineau", "traîneau", "נגרר", "trailed"],
    "upright": ["upright"],
    "stick": ["stick", "skaftdammsugare", "støvsuger med skaft", "scopa elettrica", "aspirateur balai",
              "aspirador escoba", "broom", "çubuk süpürge"],
    "handheld": ["handheld", "hand-held", "hand vac", "hand vacuum", "hand held", "el süpürgesi"],
    "robot": ["robot", "robotic", "hombot"],
    "central": ["central vacuum", "central vac"],
    "wet_dry": ["wet/dry", "wet / dry", "wet-dry", "wet & dry", "wet and dry", "wet dry",
                "islak / kuru elektrik süpürgesi"],
    "power_head": ["power head", "powerhead", "power nozzle"],
    "steam_mop": ["steam mop", "steam cleaner"],
    "floor_scrubber": ["floor scrubber", "scrubber dryer", "scrubber drier", "autolaveuse"],
    "wet_clean": ["wet and dry", "wet & dry", "wet/dry", "wet / dry", "wet-dry", "hard floor", "floor washer", "wet dry"],
    "carpet_cleaner": ["carpet cleaner", "carpet extractor", "extractor", "steamvac",
                       "portable spot cleaning machine", "halı yıkama makinesi"],
    "backpack": ["backpack", "rucksack"],
    "sweeper": ["sweeper", "carpet sweeper"],
    "mattress_vacuum": ["dedicated mattress vacuum", "dedicated mattress vacuums"],
    "vacuum_dustpan": ["touchless vacuum dustpan", "touchless vacuum dustpans"],
}
_SQUASH = re.compile(r"[\s+\-]")
_HEAD_KINDS = ("title", "og:title", "h1", "h2", "h3", "h4", "h5", "h6")
_HEAD_TAGS = ("title", "h1", "h2", "h3", "h4", "h5", "h6")
_SYNTH = re.compile(
    r"(?i)(?:^|[\s])(?:sku|title|og:title|h[1-6]|product_type|breadcrumblist(?: item)?|url path)\s*:"
)
_HEAD_LABEL = re.compile(r"(?i)^(title|og:title|h[1-6])\s*:")


def _git_env():
    """Environment for git reads of this checkout.

    The provenance list is the merge-base blob. GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE,
    an alternate object directory, and GIT_CONFIG_* can point those reads at another tree
    that lists a key, so they are dropped. A worktree file is not the baseline.
    """
    env = dict(os.environ)
    drop = {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_NAMESPACE",
        "GIT_CEILING_DIRECTORIES",
    }
    for key in list(env):
        if key in drop or key.startswith("GIT_CONFIG_"):
            del env[key]
    return env


def _git_text(root, args):
    return subprocess.run(
        ["git", "-c", "core.quotePath=false", *args],
        cwd=root, env=_git_env(), capture_output=True, text=True)


def _git_bytes(root, args, check=False):
    return subprocess.run(
        ["git", "-c", "core.quotePath=false", *args],
        cwd=root, env=_git_env(), capture_output=True, check=check)


def git_root():
    r = subprocess.run(
        ["git", "-c", "core.quotePath=false", "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, env=_git_env())
    if r.returncode != 0:
        raise SystemExit("verify_quotes: not in a git checkout")
    return r.stdout.strip()


def merge_base(root):
    """Shared commit with origin/main, else main. Unresolved is an error, not a pass."""
    for ref in ("origin/main", "main"):
        r = _git_text(root, ["merge-base", "HEAD", ref])
        sha = (r.stdout or "").strip()
        if r.returncode == 0 and sha:
            return sha
    raise SystemExit("verify_quotes: cannot find a merge-base with main")


def _squash(s):
    return _SQUASH.sub("", str(s or "")).casefold()


_squash_text = functools.lru_cache(maxsize=16)(_squash)  # the same text is searched for hundreds of codes


def contains_code(line, code):
    """True when `code` occurs in `line`.

    Spaces, hyphens and `+` inside either string are ignored, so `AR 51` and `AR-51` both count as
    `AR51`. The match cannot be preceded or followed by another letter or digit, so `501` does not
    count inside `5010` and `AR51` does not count inside `AR510`.
    """
    key = _squash(code)
    if not key or key not in _squash_text(str(line or "")):
        return False
    text = str(line or "").casefold()
    n = len(text)
    i = 0
    while i < n:
        if text[i] != key[0] or (i > 0 and text[i - 1].isalnum()):
            i += 1
            continue
        j, k = i, 0
        while k < len(key) and j < n:
            if text[j] == key[k]:
                j += 1
                k += 1
            elif k > 0 and (text[j].isspace() or text[j] in "+-"):
                j += 1
            else:
                break
        if k == len(key) and (j >= n or not text[j].isalnum()):
            return True
        i += 1
    return False


# These phrases can also modify an accessory or a cleaning product.
_SPECIALTY_FORMS = {
    "ash vacuum", "dedicated mattress vacuum", "dedicated mattress vacuums",
    "touchless vacuum dustpan", "touchless vacuum dustpans",
}
_PART_NOUN = re.compile(
    r"accessor(?:y|ies)|attachments?|adapters?|(?:pre|post)?filters?|bags?|hoses?|kits?|parts?|"
    r"nozzles?|brush(?:es)?|tools?|detergents?|solutions?|formulas?|refills?|baskets?|cartridges?|"
    r"cords?|canisters?|lids?|wheels?|motors?|seals?|gaskets?|tanks?|bins?|belts?|covers?|"
    r"liners?|canopies|wands?|tubes?|switches?|handles?|screens?|separators?|inserts?|caps?"
)
_BEFORE_MACHINE = set("before after while but when then".split())
_AFTER_MACHINE = set("is are was were has have with but includes include uses use requires require "
                     "comes come features feature provides provide offers offer can will should".split())


def _names_part(fragment, *, before):
    """Scan outward to a clause boundary, ignoring punctuation in product titles."""
    words = re.findall(r"\w+|[.!?;]", fragment.casefold())
    stops = _BEFORE_MACHINE if before else _AFTER_MACHINE
    for token in reversed(words) if before else words:
        if token in stops or token in (".", "!", "?", ";"):
            break
        if _PART_NOUN.fullmatch(token):
            return True
    return False


# A part or detergent may name the machine it fits. Require the complete
# noun phrase, optionally preceded by a single model token containing a
# digit. Also accept manuals that define the machine as the subject of a
# warranty. Split citations still require a single-model document.
_SPOT_MACHINE = re.compile(
    r'(?i)\s*(?:(?=[a-z0-9]*[0-9])[a-z0-9]+\s+)?(?:pet\s+)?portable spot cleaning machine'
    r'(?:[.]?|\s+\(["“]Machine["”]\)\s+is\s+(?:backed|covered)\s+by\b[^\n]*)\s*'
)


def form_word_hit(line, word):
    """Match a bounded manufacturer term in both scouting and verification."""
    text = line or ""
    if word == "portable spot cleaning machine":
        return _SPOT_MACHINE.fullmatch(text) is not None
    pattern = r"(?i)(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])"
    for match in re.finditer(pattern, text):
        if word not in _SPECIALTY_FORMS:
            return True
        if not (_names_part(text[:match.start()], before=True)
                or _names_part(text[match.end():], before=False)):
            return True
    return False


def form_word_in(line, typ):
    return any(form_word_hit(line, word) for word in FORM_WORDS.get(typ, ()))


def extract_text(data):
    """Full extractor output. PDF via pdftotext -layout; anything else via html_to_text."""
    tmp = tempfile.mkdtemp(prefix="vw-quote-")
    try:
        txt = os.path.join(tmp, "s.txt")
        if data[:4] == b"%PDF":
            pdf = os.path.join(tmp, "s.pdf")
            with open(pdf, "wb") as f:
                f.write(data)
            r = subprocess.run(["pdftotext", "-layout", pdf, txt], capture_output=True, text=True)
            if r.returncode != 0:
                raise SystemExit(f"pdftotext failed: {r.stderr.strip()[:200]}")
        else:
            html_to_text(data, txt)
        with open(txt, encoding="utf-8", errors="replace") as stream:
            return stream.read()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def extract_lines(data):
    """Full lines, line terminators removed, no other trimming."""
    return extract_text(data).splitlines()


class _Heads(HTMLParser):
    """title / og:title / h1–h6 strings, collapsed the same way html_to_text collapses a line."""

    SKIP = {"script", "style", "noscript", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.heads = {kind: set() for kind in _HEAD_KINDS}
        self.skip = 0
        self.capture = None
        self.buf = ""

    def _norm(self, s):
        return re.sub(r"\s+", " ", s).strip()

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): v or "" for k, v in attrs}
        if tag in self.SKIP:
            self.skip += 1
            return
        if tag == "meta" and a.get("property", "").lower() == "og:title" and a.get("content"):
            self.heads["og:title"].add(self._norm(a["content"]))
        if tag == "meta" and a.get("name", "").lower() == "og:title" and a.get("content"):
            self.heads["og:title"].add(self._norm(a["content"]))
        if tag in _HEAD_TAGS and self.capture is None:
            self.capture = tag
            self.buf = ""

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        if tag == self.capture:
            text = self._norm(self.buf)
            if text:
                self.heads[tag].add(text)
            self.capture = None
            self.buf = ""

    def handle_data(self, data):
        if self.skip or self.capture is None:
            return
        self.buf += data


def heading_hits(data, quote):
    """Which of title/og:title/h1–h6 this quote line is. Empty for PDF and for body lines."""
    if data[:4] == b"%PDF":
        return []
    parser = _Heads()
    parser.feed(data.decode("utf-8", "replace"))
    parser.close()
    hits = [kind for kind in _HEAD_KINDS if quote in parser.heads[kind]]
    m = _HEAD_LABEL.match(quote or "")
    if m and m.group(1).lower() not in hits:
        hits.append(m.group(1).lower())
    return hits


def evidence_bytes(sha, cache):
    if sha in cache:
        return cache[sha]
    base = os.environ.get("EVIDENCE_DIR")
    if not base or not sha:
        cache[sha] = None
        return None
    path = os.path.join(base, "by-sha256", sha)
    if not os.path.isfile(path):
        cache[sha] = None
        return None
    data = open(path, "rb").read()
    if hashlib.sha256(data).hexdigest() != sha:
        cache[sha] = None
        return None
    cache[sha] = data
    return data


def _walk_quotes(node, path, out):
    if isinstance(node, dict):
        if "quote" in node:
            out.append((path or "quote", node))
        for key, val in node.items():
            if key == "quote":
                continue
            _walk_quotes(val, f"{path}.{key}" if path else str(key), out)
    elif isinstance(node, list):
        for i, val in enumerate(node):
            _walk_quotes(val, f"{path}[{i}]", out)


def _codes(doc):
    codes = []
    mn = doc.get("model_number")
    if isinstance(mn, dict) and mn.get("v") not in (None, ""):
        codes.append(mn.get("v"))
    for row in doc.get("covered_model_numbers") or []:
        if isinstance(row, dict) and row.get("v") not in (None, ""):
            codes.append(row.get("v"))
    return codes


# First non-empty extracted lines that count as the document header when the title does not.
_HEADER_LINES = 12
_SUFFIX = re.compile(r"[/\-][A-Za-z0-9]{1,4}$")


def _code_token(value):
    """A brand model code: at least three characters once spaces, hyphens and + are ignored, and a digit."""
    if value in (None, ""):
        return False
    text = str(value)
    return bool(re.search(r"\d", text)) and len(_squash(text)) >= 3


def _page_codes(doc):
    codes = []
    for code in _codes(doc):
        if _code_token(code):
            codes.append(str(code))
    for alias in doc.get("aliases") or []:
        if isinstance(alias, dict) and _code_token(alias.get("v")):
            codes.append(str(alias["v"]))
    return codes


def same_identity(left, right):
    """True when two codes are the same model, including a regional suffix such as /SW or -EU."""
    a, b = str(left or ""), str(right or "")
    if _squash(a) == _squash(b) and _squash(a):
        return True
    for base, full in ((a, b), (b, a)):
        if full.startswith(base) and _SUFFIX.fullmatch(full[len(base):]):
            return True
    return False


def document_titles(data):
    """HTML title and og:title, or the PDF Title metadata. Empty when the document has none."""
    if not data:
        return []
    if data[:4] == b"%PDF":
        return _pdf_titles(data)
    parser = _Heads()
    parser.feed(data.decode("utf-8", "replace"))
    parser.close()
    titles = []
    for kind in ("title", "og:title"):
        for text in sorted(parser.heads.get(kind) or []):
            if text and text not in titles:
                titles.append(text)
    return titles


def _pdf_titles(data):
    tmp = tempfile.mkdtemp(prefix="vw-pdfinfo-")
    try:
        path = os.path.join(tmp, "s.pdf")
        with open(path, "wb") as f:
            f.write(data)
        try:
            r = subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    titles = []
    for line in (r.stdout or "").splitlines():
        if line.startswith("Title:"):
            title = line.split(":", 1)[1].strip()
            if title:
                titles.append(title)
    return titles


def header_text(lines):
    picked = []
    for line in lines:
        if str(line).strip():
            picked.append(line)
        if len(picked) >= _HEADER_LINES:
            break
    return "\n".join(picked)


def codes_present(text, codes):
    return [code for code in codes if code and contains_code(text, code)]


def _compact_prefix(code):
    """Leading letter run of a model code whose remainder contains a digit.

    Spaces and plus signs are ignored in the remainder, so Jet 75+ teaches Jet and VC-U314V
    teaches VC. A name with no digit does not teach a prefix.
    """
    text = str(code or "").strip()
    m = re.match(r"([A-Za-z]{2,})", text)
    if not m:
        return None
    rest = re.sub(r"[\s+]", "", text[m.end():])
    if rest[:1] in "-+":
        rest = rest[1:]
    if not re.search(r"\d", rest):
        return None
    return m.group(1).upper()


def brand_code_patterns(codes):
    """One pattern per brand prefix, including codes that have no page yet.

    A token is the prefix, an optional hyphen or plus, then any alphanumeric run that contains
    at least one digit, then an optional / or - suffix. VS20R9046T3 teaches VS, and the same
    expression then matches VS7000, VR8000, VC-U314V, VC-S112V, and VC-RL50V/RA50V. The run is
    greedy and stops only at a non-alphanumeric, so VS20 inside VS20R9046T3 is not its own token.
    """
    prefixes = set()
    for code in codes:
        if not _code_token(code):
            continue
        prefix = _compact_prefix(code)
        if prefix:
            prefixes.add(prefix)
    compiled = []
    for prefix in sorted(prefixes):
        compiled.append(re.compile(
            rf"(?i)(?<![A-Za-z0-9]){re.escape(prefix)}[-+]?"
            rf"[A-Za-z0-9]*\d[A-Za-z0-9]*"
            rf"(?:[/\-][A-Za-z0-9]+)?(?![A-Za-z0-9])"
        ))
    return compiled


def tokenizes_as_code(code, patterns):
    """True when the whole filed code is one model-code token.

    Spaces and plus signs are ignored, as they are in contains_code. Trailing asterisks are
    redaction marks in the registry (VS15A60****), not part of the token.
    """
    folded = re.sub(r"[\s+]", "", str(code).strip()).rstrip("*")
    if not folded:
        return False
    return any(rx.fullmatch(folded) for rx in patterns)


def _is_own_code(token, own_codes):
    return any(same_identity(token, mine) for mine in own_codes)


def foreign_model_tokens(text, patterns, own_codes):
    """Tokens that match the brand's model-code pattern and are not this page's code or alias."""
    found = []
    seen = set()
    for rx in patterns or []:
        for match in rx.finditer(text or ""):
            token = match.group(0)
            key = _squash(token)
            if not key or key in seen or _is_own_code(token, own_codes):
                continue
            seen.add(key)
            found.append(token)
    return found


def load_brand_catalog(root, brand=None):
    """brand -> [(page id, model code)] from model pages. Aliases and model numbers only."""
    catalog = {}
    base = os.path.join(root, "data", "models")
    if not os.path.isdir(base):
        return catalog
    for brand_name in os.listdir(base):
        if brand is not None and brand_name != brand:
            continue
        bdir = os.path.join(base, brand_name)
        if not os.path.isdir(bdir):
            continue
        rows = []
        for name in os.listdir(bdir):
            if not name.endswith((".yaml", ".yml")):
                continue
            loaded = load_doc(os.path.join(bdir, name))
            if not isinstance(loaded, dict) or loaded.get("kind") != "model":
                continue
            ident = loaded.get("id") or os.path.splitext(name)[0]
            for code in _page_codes(loaded):
                rows.append((ident, code))
        catalog[brand_name] = rows
    return catalog


def untokenized_registry_codes(root, brand, samples=()):
    """Filed model codes and aliases of `brand` that are not one model-code token.

    `samples` are extra strings, filed or not, that must tokenize under the same patterns.
    """
    codes = [code for _pid, code in load_brand_catalog(root, brand=brand).get(brand, [])]
    if not codes:
        return ["no filed codes loaded"]
    patterns = brand_code_patterns(codes)
    missing = []
    seen = set()
    for code in list(codes) + list(samples):
        if code in seen or tokenizes_as_code(code, patterns):
            seen.add(code)
            continue
        seen.add(code)
        missing.append(code)
    return missing


def other_brand_codes(doc, catalog):
    """Model codes of the same brand that are not this page's model (regional suffix counts as the same model)."""
    own = _page_codes(doc)
    out = []
    seen = set()
    for pid, code in (catalog or {}).get(doc.get("brand"), []):
        if pid == doc.get("id"):
            continue
        if any(same_identity(code, mine) for mine in own):
            continue
        key = _squash(code)
        if key in seen:
            continue
        seen.add(key)
        out.append(code)
    return out


# Printed text that looks like a model number and is not one. Each is narrow: anything else still counts as a model.
_NOT_A_MODEL = re.compile(
    r"(?i)(?<![\w-])1[-. ]8\d\d[-. ]\d{3}[-. ]\d{4}(?!\w)"  # a toll-free phone number
    r"|(?<![\w-])[a-z]\d-\d(?=\u2014|\s?:\s)"  # a step reference, "E2-5\u2014Reinstall the roller", "E2-5 : Remettez"
    r"|(?<=with )[a-z]+\d+(?= motor\b)"  # a motor's name, "with SVX2 Motor Technology"
    r"|(?<![\w-])[a-z]{1,4}bat\d{3,6}(?!\w)"  # a battery pack, "RVBAT850"
)


def only_longer_name(text, own_codes, other_codes):
    """True when the text holds this page's name only inside a longer model's: "L40 Ultra Gen2" for the L40 Ultra."""
    text = str(text or "")
    if not codes_present(text, own_codes):
        return False
    squash = lambda s: re.sub(r"[\s_-]+", "", str(s)).casefold()
    own = {squash(code) for code in own_codes if code}
    longer = {squash(code) for code in other_codes}
    for code in sorted((c for c in longer if c not in own and any(o in c for o in own)), key=len, reverse=True):
        text = re.sub(r"(?i)(?<![a-z0-9])" + r"[\s_-]*".join(map(re.escape, code)) + r"(?![a-z0-9])", " | ", text)
    return not codes_present(text, own_codes)


def _own_forms(code):
    """This page's model as a manual prints it: the file name in the footer ("NV360_series_IB_E_Mv14",
    where the end is a version), a masked number ("SW10******" for SW100400US), or the code itself.

    "NV650_750_Series_Mv10" holds two model numbers, so it is not one of these.
    """
    name = re.escape(code)
    start = re.escape(code[:4]) if re.fullmatch(r"[A-Za-z]{2}\d{2}[A-Za-z0-9]+", code) else None
    return re.compile(
        rf"(?i)(?<!\S){name}(?:_?series)?(?:_[a-z]+)*_m?v\d{{1,3}}(?:_\d{{6}})?(?!\w)"
        + (rf"|(?<![a-z0-9]){start}\*{{4,}}" if start else "")
        + rf"|(?<![a-z0-9]){name}(?![a-z0-9+])")


_own_forms = functools.lru_cache(maxsize=256)(_own_forms)


def _other_model_in(text, own_codes, other_codes, patterns):
    """True when the text names a model of this brand that is not this page's.

    This page's own full name does not count as the shorter model it starts with ("FLOOR ONE S7"
    in "FLOOR ONE S7 ARTIST"). A longer name that holds this page's ("S7 Pro" on the S7 page) counts.
    """
    text = _NOT_A_MODEL.sub(" ", str(text or ""))
    longer = [code for code in other_codes if any(contains_code(str(code), mine) for mine in own_codes)]
    if codes_present(text, longer):
        return True
    for code in sorted(map(str, own_codes), key=len, reverse=True):
        text = _own_forms(code).sub(" ", text)
    return bool(codes_present(text, other_codes) or foreign_model_tokens(text, patterns, own_codes))


# A PDF Title path: whitespace-bounded run that contains at least one slash.
_SLASH_RUN = re.compile(r"(?<!\S)\S*(?:/\S*)+")
# Class, id, and data-* names and values. Matched as a search, case-insensitive, not as a fixed list.
_GUARD_REGION = re.compile(
    r"(?i)(?:carousel|also.?viewed|alsoViewed|related|recommend|product-card|listing-card|sponsored)"
)
# Blocks after the primary heading, including whitespace, within which the Item#/model line must sit.
_HEADING_ITEM_MAX_BLOCKS = 3
_PRODUCT_TITLE = re.compile(r"(?i)product[-_\s]?title")
# Item# / model line. "Models" (a list) does not match. "#" is not a word
# character, so a word boundary after Item# would fail before the code.
_ITEM_MODEL_LINE = re.compile(
    r"(?i)(?<![a-z0-9])(?:"
    r"item\s*(?:#|no\.?|number)(?![a-z])|"
    r"model(?:\s*(?:#|no\.?|number|code))?(?![a-z0-9])"
    r")"
)


def pdf_title_model_text(title, own_codes):
    """Text of a PDF Title that still counts toward other-model detection.

    When the first whitespace token is this page's model code, later slash-separated
    segments are a catalog path (`SBAN0 41/USA/ClassicC1/Turbo Team/P/LOWE`) and are
    removed. A token that is not inside that path, including another model code, stays.
    A title whose first token is not this page's code is unchanged, so `SBAN0/SBCN0`
    is still two models.
    """
    text = str(title or "").strip()
    if not text:
        return text
    parts = text.split(None, 1)
    if not _is_own_code(parts[0], own_codes):
        return text
    if len(parts) == 1:
        return parts[0]
    rest = _SLASH_RUN.sub(" ", parts[1])
    rest = re.sub(r"\s+", " ", rest).strip()
    if not rest:
        return parts[0]
    return parts[0] + " " + rest


def _norm_ws(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _heading_identities(text, own_codes, patterns):
    """Distinct model identities in a heading. Own codes collapse to one identity.

    Slash-separated pieces are counted on their own, so `ZX9 / ZX8` is two models
    even when the optional slash suffix would glue them into one token.
    """
    chunks = [_norm_ws(text)]
    chunks.extend(_norm_ws(part) for part in re.split(r"\s*/\s*|\s+and\s+", str(text or ""), flags=re.I))
    found = []

    def add(token):
        token = str(token or "").strip()
        if not token:
            return
        if any(same_identity(token, prev) for prev in found):
            return
        if _is_own_code(token, own_codes) and any(_is_own_code(prev, own_codes) for prev in found):
            return
        found.append(token)

    for chunk in chunks:
        if not chunk:
            continue
        for rx in patterns or []:
            for match in rx.finditer(chunk):
                add(match.group(0))
        for code in own_codes or []:
            if contains_code(chunk, code):
                add(code)
    return found


class _Struct(HTMLParser):
    """Block lines tagged as primary-heading candidates, with guarded-region state.

    An ancestor is guarded when its class, id, or data-* name or value matches the guard
    pattern, or when it carries data-carousel. Other attributes do not guard.
    Whitespace-only blocks are kept so they cannot hide a guarded element or text
    between the heading and the Item# line. `head` is skipped, matching html_to_text.
    """

    SKIP = {"script", "style", "noscript", "svg", "head"}
    BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "br",
             "section", "table", "ul", "ol", "dt", "dd", "article", "aside"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.guard = 0
        self.open = []
        self.line = ""
        self.td = 0
        self.section = None
        self.events = []

    def _attrs(self, attrs):
        return {str(k).lower(): (v or "") for k, v in attrs}

    def _opens_guard(self, attrs):
        for key, val in attrs.items():
            if key == "data-carousel":
                return True
            if key in ("class", "id") or key.startswith("data-"):
                if _GUARD_REGION.search(key) or _GUARD_REGION.search(val or ""):
                    return True
        return False

    def _is_product_title(self, attrs):
        blob = " ".join(attrs.get(k, "") for k in ("class", "id", "itemprop"))
        return bool(_PRODUCT_TITLE.search(blob))

    def _guard_boundary(self):
        """A guarded element opened here, even when it has no text of its own."""
        self.events.append({
            "text": "",
            "blank": False,
            "heading": False,
            "primary": False,
            "h1": False,
            "guarded": True,
        })

    def handle_starttag(self, tag, attrs):
        a = self._attrs(attrs)
        opened = self._opens_guard(a)
        # Text before this tag still belongs to the parent, so flush it first.
        if tag in self.SKIP:
            self.skip += 1
        elif tag in ("td", "th"):
            self.line += "    "
            self.td += 1
        elif tag in self.BLOCK and not self.td:
            self._flush()
        self.open.append((tag, opened))
        if opened:
            self.guard += 1
            self._guard_boundary()
        if self.skip or self.section is not None:
            return
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            kind = "primary" if tag == "h1" else "subhead"
            self.section = (kind, tag)
        elif self._is_product_title(a):
            self.section = ("primary", tag)

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        if tag in ("td", "th"):
            self.td = max(0, self.td - 1)
        if self.section and tag == self.section[1]:
            self._flush(heading=True)
            self.section = None
        elif tag in self.BLOCK and not self.td:
            self._flush()
        for i in range(len(self.open) - 1, -1, -1):
            if self.open[i][0] != tag:
                continue
            for _t, opened in self.open[i:]:
                if opened:
                    self.guard = max(0, self.guard - 1)
            del self.open[i:]
            break

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self.skip:
            return
        self.line += re.sub(r"\s+", " ", data)

    def _flush(self, heading=False):
        raw = self.line
        self.line = ""
        text = raw.strip()
        primary = bool(heading) and self.section and self.section[0] == "primary"
        is_h1 = bool(heading) and self.section and self.section[1] == "h1"
        if not text:
            if not raw:
                return
            self.events.append({
                "text": "",
                "blank": True,
                "heading": False,
                "primary": False,
                "h1": False,
                "guarded": self.guard > 0,
            })
            return
        self.events.append({
            "text": text,
            "blank": False,
            "heading": bool(heading),
            "primary": primary,
            "h1": is_h1,
            "guarded": self.guard > 0,
        })

    def close(self):
        self._flush(heading=bool(self.section))
        super().close()


def page_structure(data):
    """Ordered block lines for an HTML document. Empty for PDF and non-bytes."""
    if not data or data[:4] == b"%PDF":
        return []
    parser = _Struct()
    parser.feed(data.decode("utf-8", "replace"))
    parser.close()
    return parser.events


def _primary_heading_index(events):
    """Index of the first unguarded h1, or the first unguarded product title when there is no h1."""
    h1s = [
        i for i, ev in enumerate(events)
        if ev.get("primary") and ev.get("h1") and not ev.get("guarded") and not ev.get("blank")
    ]
    if not h1s:
        h1s = [
            i for i, ev in enumerate(events)
            if ev.get("primary") and not ev.get("guarded") and not ev.get("blank")
        ]
    if not h1s:
        return None
    return h1s[0]


def _item_model_line(text, own_codes):
    return bool(_ITEM_MODEL_LINE.search(text or "")) and any(contains_code(text, code) for code in own_codes)


def _item_directly_beneath(events, index, own_codes):
    """The Item#/model block under the heading, or None.

    Directly beneath means the next non-blank block. Whitespace-only blocks may sit
    in between and still count toward the distance, but a guarded block (including an
    empty one) or any other heading or text ends the search. The Item#/model line
    itself has to be outside every guarded region. The window is
    `_HEADING_ITEM_MAX_BLOCKS` blocks, including the line.
    """
    seen = 0
    for ev in events[index + 1:]:
        seen += 1
        if seen > _HEADING_ITEM_MAX_BLOCKS:
            return None
        if ev.get("guarded"):
            return None
        if ev.get("blank"):
            continue
        if ev.get("heading"):
            return None
        if _item_model_line(ev.get("text"), own_codes):
            return ev
        return None
    return None


def evidenced_primary_heading(data, own_codes, patterns=None):
    """Primary heading text when it is alias evidence for this page's model code.

    The heading is outside a guarded region, it names at most one model identity, and
    the next non-blank block within three blocks is an unguarded Item# or model line
    for this page's code. None otherwise.
    """
    events = page_structure(data)
    index = _primary_heading_index(events)
    if index is None:
        return None
    heading = events[index]
    if len(_heading_identities(heading["text"], own_codes, patterns)) > 1:
        return None
    if _item_directly_beneath(events, index, own_codes) is None:
        return None
    return heading["text"]


def same_line_alias_evidence(lines, alias, codes):
    """True when one extracted line contains both the alias and a model code.

    Spaces, hyphens, and plus signs are ignored, as in contains_code. Region guards
    do not apply: a line is evidence wherever it sits.
    """
    if not alias or not codes:
        return False
    for line in lines or []:
        if contains_code(line, alias) and any(contains_code(line, code) for code in codes):
            return True
    return False


def heading_alias_evidence(data, alias, own_codes, patterns=None):
    """True when `alias` sits in an evidenced primary heading."""
    if not alias:
        return False
    heading = evidenced_primary_heading(data, own_codes, patterns)
    return bool(heading) and contains_code(heading, alias)


def alias_evidence(data, lines, alias, own_codes, patterns=None):
    """True when the alias is tied to this page's model code.

    Same-line evidence is unchanged. Heading evidence is the additional path: the
    alias is in the primary heading and the model code is on the Item# or model
    line directly beneath it.
    """
    if same_line_alias_evidence(lines, alias, own_codes):
        return True
    return heading_alias_evidence(data, alias, own_codes, patterns)


def one_model_alias_evidence(lines, quote, alias, model_number, own_codes, other_codes, patterns=None):
    """True when a document confirmed to be about one machine prints both of its names, on any lines.

    The page's model number has to be printed too: an alias alone does not say whose it is.
    The cited line holds the alias and names no other model. `SW10******` on it is the maker's
    wildcard for the rating codes of that same machine, not a model.
    """
    rest = re.sub(r"[\w-]+\*+", " ", quote)
    return (contains_code(quote, alias) and not same_identity(alias, model_number)
            and not _other_model_in(rest, list(own_codes) + [alias], other_codes, patterns)
            and any(contains_code(line, model_number) for line in lines))


def _without_lines(text, skip):
    if not skip:
        return text
    kept = [line for line in str(text).splitlines() if _norm_ws(line) not in skip]
    return "\n".join(kept)


_REPLACEMENT_ROW = re.compile(
    r"(?i)\W*(?:replacement|compatible) (?:filter|bag|belt|brush ?roll|battery|batterie)s?(?: (?:no|number|part number|model))?[\s:.#]+"
    r"([a-z0-9-]*\d[a-z0-9-]*(?:(?:\s*[,&/]\s*|\s+and\s+)[a-z0-9-]*\d[a-z0-9-]*)*)\s*\Z")
_LABELLED_MODEL = re.compile(r"(?i)\W*(?:model|item)(?: (?:no|number|#))?[\s:.#]+(\S+)(?: new)?\s*\Z")


def replacement_numbers(lines, own_codes, other_codes):
    """Part numbers from rows that hold nothing else, such as "Replacement Filters  VPF10, VPF20".

    A number that is a vacuum on record, or this page's own, is never treated as a part.
    """
    found = set()
    for line in lines:
        m = _REPLACEMENT_ROW.match(str(line)) if len(str(line)) < 120 else None
        if m:
            found.update(re.findall(r"(?i)[a-z0-9-]*\d[a-z0-9-]*", m.group(1)))
    known = list(own_codes) + list(other_codes)
    return {n for n in found if not any(contains_code(n, c) or contains_code(str(c), n) for c in known)}


def single_model_document(data, lines, own_codes, other_codes, patterns=None):
    """True when the title or the first header lines name this page's model and no other brand model.

    (a) the title, or the first header lines, contain exactly one model identity and it is this page's.
    (b) no other model code from the same brand appears in the title or anywhere in the extracted text.
    A model code is a registered code, or any token that matches the brand's model-code pattern
    (prefix, optional hyphen or plus, an alphanumeric run containing a digit, optional / or -
    suffix) and is not this page's code or one of its registered aliases.
    A PDF Title whose first token is this page's code does not contribute later slash-separated
    segments as other model tokens. An evidenced primary heading is this page's alias: model
    tokens that appear only on that heading are not other models. The Item# or model line
    for this page's code still has to be the next non-blank unguarded block beneath it.
    A number listed as the page's replacement filter, bag, belt, brush roll or battery is a part.
    """
    titles = document_titles(data)
    if data and data[:4] == b"%PDF":
        titles = [pdf_title_model_text(title, own_codes) for title in titles]
    heading = None
    if data and data[:4] != b"%PDF":
        heading = evidenced_primary_heading(data, own_codes, patterns)
    skip = {_norm_ws(heading)} if heading else set()

    parts = replacement_numbers(lines, own_codes, other_codes)
    part = re.compile(r"(?i)(?<![a-z0-9-])(?:" + "|".join(map(re.escape, sorted(parts, key=len, reverse=True))) + r")(?![a-z0-9-])") if parts else None

    def others(text):
        text = _without_lines(text, skip)
        return _other_model_in(part.sub(" ", text) if part else text, own_codes, other_codes, patterns)

    regions = []
    if titles:
        regions.append("\n".join(titles))
    regions.append(header_text(lines))
    named = False
    for region in regions:
        if not str(region).strip():
            continue
        if codes_present(region, own_codes) and not others(region):
            named = True
            break
    # The Item#/model line under an evidenced heading names this model even when
    # it sits past the header window. Other model codes elsewhere still fail below.
    if heading and not named:
        named = True
    # So does a line that is only "Model No. CHV1410B" or "81615", wherever the menus above it end.
    if not named and data and data[:4] != b"%PDF":
        labelled = [m.group(1) for m in map(_LABELLED_MODEL.match, map(str, lines)) if m]
        alone = any(str(line).strip().casefold() == str(code).casefold() for line in lines for code in own_codes)
        named = (bool(labelled) or alone) and all(codes_present(code, own_codes) for code in labelled)
    if not named:
        return False
    blob = "\n".join(list(titles) + list(lines))
    return not others(blob)


_PAIR_LOC = re.compile(r"lines\s+(\d+)\s+and\s+(\d+)\Z")


def type_basis_pair(loc):
    """1-based (code line, form line) when loc records a split type_basis.

    The text is `lines 12 and 34`. The first number is the line that carries the
    bounded model code and is the stored quote. The second is the line that
    carries the form word. A single `line 12`, a page loc, or any other text is
    not a pair, so those claims stay on the one-line rule.
    """
    m = _PAIR_LOC.fullmatch(str(loc or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def _reviewed_wet_dry(doc, node, data, lines, n, m, source_type):
    """Numatic's mode heading on a reviewed product page, never a bare 'wet or dry' mention."""
    src = node.get("src")
    if (doc.get("brand") != "numatic" or doc.get("type") != "wet_dry"
            or source_type not in ("mfr_product_page_auto", "oem_web")
            or not str(src).startswith("numatic-")
            or (doc.get("id"), src, n, m) not in type_checked()
            or not n < m <= n + 10 or lines[m - 1] != "Ready for Wet or Dry"
            or node.get("v") != "Wet or Dry"):
        return False
    code = str((doc.get("model_number") or {}).get("v") or "")
    if not code or not re.fullmatch(r"[A-Z]+[0-9]+", code):
        return False
    subject = lines[n - 1]
    if not (subject == f"Simplex One-Motored Model – {code}"
            or subject.startswith(f"The best-selling {code} provides ") and subject.endswith("be it wet or dry.")):
        return False
    # A separate WooCommerce "related products" grid can reuse these labels.
    # Decline this layout rather than treating a nearby card as the machine description.
    if re.search(rb"(?i)\b(?:related\s+products|products\s+related)\b", data):
        return False
    # On paired pages the title can name two machines. Require the model's own visible h1.
    rows, _ = dom_lint.index_document(data)
    if [text for text, _ in rows] != lines or [text for text, flags in rows if "h1" in flags] != [code]:
        return False
    section = rows[max(0, n - 6):m]
    if any(dom_lint.context_violation(flags, True) for _, flags in rows if "h1" in flags):
        return False
    if any(dom_lint.context_violation(rows[i - 1][1], False) for i in (n, m)):
        return False
    if any(re.search(r"(?i)\b(?:not|never|except|excluding|only|unless|without)\b", text) for text, _ in section):
        return False
    # The same paragraph applies the filter change to all the machines it describes.
    return any(not dom_lint.context_violation(flags, False)
               and text.startswith("All machines are wet or dry and ")
               and "exchange a dry filter for wet safety float valve" in text
               for text, flags in section)



def _split_type_basis(doc, field, node, data, lines, codes, catalog, fails, source_type):
    """Check a two-line type_basis against the extracted document.

    The stored quote must be line N exactly. Line M is read back from the same
    extract. A form line that names another model is reported on its own, so it
    is not folded into the single-model guard failure.
    """
    page = doc.get("id") or "?"
    n_code, n_form = type_basis_pair(node.get("loc"))
    if n_code == n_form or n_code < 1 or n_form < 1 or n_code > len(lines) or n_form > len(lines):
        _fail(fails, page, field, "type_basis line number is outside the extracted document")
        return
    code_line = lines[n_code - 1]
    form_line = lines[n_form - 1]
    if code_line != node.get("quote"):
        _fail(fails, page, field, "type_basis code line does not match the stored quote")
    import copycheck
    cap = copycheck.QUOTE_FAIL
    for label, text in (("code", code_line), ("form", form_line)):
        heads = heading_hits(data, text)
        if heads:
            _fail(fails, page, field, "type_basis " + label + " line is a heading (" + ", ".join(heads) + ")")
        words = len(text.split())
        if words > cap:
            _fail(fails, page, field, f"type_basis {label} line is {words} words (cap {cap})")
    if not any(contains_code(code_line, c) for c in codes):
        _fail(fails, page, field, "type_basis code line does not contain the model code")
    typ = doc.get("type")
    if not form_word_in(form_line, typ) and not _reviewed_wet_dry(doc, node, data, lines, n_code, n_form, source_type):
        _fail(fails, page, field, f"type_basis form line does not contain a form word for type {typ}")
    own = _page_codes(doc) or [c for c in codes if _code_token(c)]
    brand_codes = [code for _pid, code in (catalog or {}).get(doc.get("brand"), [])]
    patterns = brand_code_patterns(brand_codes)
    others = other_brand_codes(doc, catalog)
    if _other_model_in(form_line, own, others, patterns):
        _fail(fails, page, field, "type_basis form line names another model")
    elif not (single_model_document(data, lines, own, others, patterns)
              or (page, node.get("src"), n_code, n_form) in type_checked()
              or data[:4] == b"%PDF" and (page, node.get("src")) in one_model_documents()):
        _fail(fails, page, field, "type_basis document is not a single-model sheet")


@functools.lru_cache(maxsize=1)
def type_checked(path=None):
    """{(page, source, code line, form line)} that someone confirmed by reading the page, see tools/type-checked.yaml."""
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "type-checked.yaml")
    if not os.path.exists(path):
        return frozenset()
    with open(path, encoding="utf-8") as stream:
        rows = (yaml.safe_load(stream) or {}).get("checked") or []
    return frozenset((r["id"], r["source"], *r["lines"]) for r in rows if r.get("why") and len(r.get("lines") or []) == 2)


@functools.lru_cache(maxsize=1)
def one_model_documents(path=None):
    """{(page, source)} of maker PDFs that someone confirmed are about one machine, see tools/one-model-documents.yaml."""
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "one-model-documents.yaml")
    if not os.path.exists(path):
        return frozenset()
    with open(path, encoding="utf-8") as stream:
        rows = (yaml.safe_load(stream) or {}).get("checked") or []
    return frozenset((r["id"], r["source"]) for r in rows if r.get("why"))


def _fail(fails, page, field, reason):
    fails.append((page, field, reason.replace("\n", " ").replace("\t", " ")))


def _is_alias_field(field):
    return (
        field == "aliases"
        or field.startswith("aliases[")
        or field.endswith(".aliases")
        or ".aliases[" in field
    )


def _alias_identity(node):
    """Value, source, and quote. A note-only edit does not reopen the evidence check."""
    if not isinstance(node, dict):
        return None
    return (node.get("v"), node.get("src"), node.get("quote"))


def _base_alias_identities(base_doc):
    """Alias claims on the merge-base page.

    None when there is no base page, so every alias on a new page is checked.
    """
    if not isinstance(base_doc, dict):
        return None
    found = set()
    for alias in base_doc.get("aliases") or []:
        ident = _alias_identity(alias)
        if ident is not None:
            found.add(ident)
    return found


# h1 and spec-table quotes are accepted only from these, and only when the
# document passes the one-model guard for this page's own model.
_OEM_OWN_SOURCE = {"oem_web", "oem_manual", "mfr_product_page_auto"}


def _own_model_page(doc, data, lines, catalog, source_type):
    """True for this model's own OEM product page or official OEM manual.

    The source type is oem_web, mfr_product_page_auto, or oem_manual, and
    single_model_document passes. h2–h6 are not accepted by this result.
    """
    if source_type not in _OEM_OWN_SOURCE:
        return False
    own = _page_codes(doc) or [c for c in _codes(doc) if _code_token(c)]
    brand_codes = [code for _pid, code in (catalog or {}).get(doc.get("brand"), [])]
    return single_model_document(
        data, lines, own, other_brand_codes(doc, catalog), brand_code_patterns(brand_codes))


def _quote_loc_key(node):
    return (node.get("quote"), node.get("src"), node.get("loc"))


def _base_quote_keys(base_doc):
    """Quote text, source, and loc already on the merge-base page.

    None when there is no base page, so every quote on a new page is checked.
    An unchanged quote is not a new DOM or PDF-loc hold. --strict-dom does not
    use this set.
    """
    if not isinstance(base_doc, dict):
        return None
    found = set()
    quotes = []
    _walk_quotes(base_doc, "", quotes)
    for _field, node in quotes:
        if isinstance(node, dict):
            found.add(_quote_loc_key(node))
    return found


_TITLE_LOC = re.compile(r"line\s+(\d+)(?:\s+and\s+title|,\s+title\s+and\s+line\s+(\d+))\Z")
# Form words that are too loose in a title. "Hard Floor Cordless Vacuum" is a stick,
# "Dust Extractor" is a shop vac, and "Floor Broom" may have no motor.
_TITLE_WEAK = {"hard floor", "extractor", "broom"}
_TITLE_FLOOR_MOP = re.compile(r"(?i)(?<![a-z])hard floors? (?:(?!steam)[a-z]+ )?mops?(?![a-z])")
# These name a body shape. The title must also say it is a vacuum, because
# "Handheld Steamer" and "Upright Carpet & Upholstery Cleaner" are other machines.
_TITLE_SHAPES = {"canister", "upright", "stick", "handheld", "backpack"}
_TITLE_VACUUM = re.compile(
    r"(?i)(?<![a-z])(?:vac(?:s|uums?)?|aspirateurs?|aspiradoras?|aspirador|aspirapolvere|"
    r"staubsauger|dammsugare|støvsuger|stofzuigers?)(?![a-z])")
# Words that mean the title may describe another kind of machine. They never prove a type.
_TITLE_HINTS = {
    "wet_clean": re.compile(r"(?i)(?<![a-z])(?:mops?|floor washers?)(?![a-z])"),
    "steam_mop": re.compile(r"(?i)(?<![a-z])steam(?:er|ers)?(?![a-z])"),
    "floor_scrubber": re.compile(r"(?i)(?<![a-z])scrubbers?(?![a-z])"),
    "carpet_cleaner": re.compile(
        r"(?i)(?<![a-z])(?:carpets? (?:cleaners?|washers?)|deep cleaners?|spot cleaners?|stain removers?|"
        r"upholstery cleaners?)(?![a-z])"),
}
_TITLE_PARTS = re.compile(
    r"(?i)(?<![a-z])(?:parts?|accessor(?:y|ies)|filters?|bags?|batter(?:y|ies)|chargers?|belts?|"
    r"brush ?rolls?|hoses?|attachments?|solutions?|formulas?|detergents?|replacements?|refills?|compatible)(?![a-z])")
# An upright carpet cleaner is a carpet cleaner, so no second line can make it an upright.
_TITLE_OUTRANKS = {"carpet_cleaner", "steam_mop", "floor_scrubber"}
# "Wet dry vacuum" is used for shop vacs and for floor washers. These settle it.
_TITLE_TIE = {
    "wet_dry": re.compile(r"(?i)(?<![a-z])(?:shop[ -]?vac(?:uum)?s?|garage|workshop|jobsite|blower)(?![a-z])"),
    "wet_clean": re.compile(r"(?i)(?<![a-z])(?:mops?|floor washers?|hard floors?|hard surfaces?)(?![a-z])"),
}
# Tank gallons and peak horsepower are printed for shop vacs. Floor washers are sold without either.
_TITLE_SHOP = re.compile(r"(?i)(?<![a-z0-9.])\d+(?:\.\d+)?[ -]?(?:gal(?:lons?)?|peak[ -]hp)(?![a-z])|(?<![a-z])(?:garage|workshop|jobsite|blower)(?![a-z])")
_TITLE_CARPET = re.compile(r"(?i)(?<![a-z])carpets? (?:&|and|\+) upholstery (?:cleaners?|washers?)(?![a-z])")
_TITLE_HANDVAC = re.compile(r"(?i)(?<![a-z])handvacs?(?![a-z])")
_MAKER_SOURCE = re.compile(r"(?:oem|mfr)_")


def type_basis_title(loc):
    """(code line, settling line or None) when loc says the type comes from the title."""
    m = _TITLE_LOC.fullmatch(str(loc or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)) if m.group(2) else None


_OWN_TITLE_LOC = re.compile(r"page title(?: and line (\d+))?\Z")
# Words that make a longer model name when they follow the model number in a title.
_TITLE_EDITION = re.compile(
    r"(?i)\s*(?:[-/+]\s?[a-z0-9]|\+|(?:\d|[ivx]+|gen(?:eration)?|series|plus|pro|max|ultra|maxv|mini|lite|se|evo|neo|xl|combo|flex|turbo|"
    r"omni|complete|essential|advanced|deluxe|elite|premium|origin|absolute|extra|animal|pet|steam|pure|classic|special|edition)(?![a-z]))")
_TITLE_CAPS = re.compile(r"\s*([A-Z]{1,4})(?![A-Za-z])")  # "F25 LT", "F25 ACE"; the words below are not names
_TITLE_NOT_NAMES = {"A", "AND", "AUTO", "BAG", "BLUE", "CAR", "DRY", "FOR", "GRAY", "GREY", "HAND", "HEPA", "MOP", "RED", "VAC", "WET", "WITH"}


def _plain(title):
    """A title without trademark signs, so `Roomba® 105` reads as `Roomba 105`."""
    return re.sub(r"[®™©]", "", str(title or ""))


def own_title_loc(loc):
    """(settling line or None,) when loc says the page's own title names the model and the type."""
    m = _OWN_TITLE_LOC.fullmatch(str(loc or "").strip())
    return (int(m.group(1)) if m.group(1) else None,) if m else None


def names_exactly(title, code, brand=None):
    """True when the title prints this model number and does not go on into a longer name."""
    title, pattern = _plain(title), r"[\s+\-]*".join(re.escape(c) for c in _squash(code))
    if brand:  # "SL18115 - Stanley" ends with the maker's name; "- S" is not an edition
        maker = r"[\s\-]+".join(re.escape(w) for w in re.findall(r"\w+", str(brand)))
        title = re.sub(rf"(?i)\s+[-–|]\s*{maker}\s*\Z", "", title) if maker else title
    for m in re.finditer(rf"(?i)(?<![a-z0-9]){pattern}(?![a-z0-9])", title) if pattern else ():
        before = _squash(re.sub(r"[^\w\s]", "", title[:m.start()]))
        coded, caps = _code_token(code), _TITLE_CAPS.match(title, m.end())
        if str(code).rstrip().endswith("+"):  # "PowerDash Pet+" is not the "PowerDash Pet"
            if not re.match(r"(?i)\s*(?:\+|plus(?![a-z]))", title[m.end():]) and not m[0].endswith("+"):
                continue
        elif _TITLE_EDITION.match(title, m.end()) or m[0].endswith("+") or caps and caps[1] not in _TITLE_NOT_NAMES:
            continue
        if not coded and (before not in ("", _squash(brand)) or re.match(r"\s*[^\s|]*\d", title[m.end():])):
            continue  # a name without a digit opens the title, and "Roomba Combo j9+" is not the "Roomba Combo"
        return True
    return False


def nickname(title, exact, codes):
    """True when a title is the machine's name run together with its number: "Henry200" on the page "Henry HVR200"."""
    m = re.fullmatch(r"([A-Za-z]{3,}) ?(\d{2,})(?: HEPA)?", _plain(title).strip())
    return bool(m and m[1] in _plain(exact).split() and any(re.findall(r"\d+", str(code)) == [m[2]] for code in codes))


def maker_titles(data):
    """title, og:title, and the h1 when there is only one. The PDF Title for a PDF."""
    titles = list(document_titles(data))
    if data and data[:4] != b"%PDF":
        parser = _Heads()
        parser.feed(data.decode("utf-8", "replace"))
        parser.close()
        if len(parser.heads["h1"]) == 1:
            titles += [t for t in parser.heads["h1"] if t not in titles]
    return titles


def title_types(title):
    """(types the title proves, every type it might mean). Both empty for a parts title."""
    if not title or _TITLE_PARTS.search(title):
        return set(), set()
    title = _TITLE_HANDVAC.sub("Hand Vac", title)
    proved = set()
    for typ, words in FORM_WORDS.items():
        # A plural is the maker's own product group: "Little Green 3369 | BISSELL Carpet Cleaners". "Robotics" is a company name.
        if not any(form_word_hit(title, w) or w != "robotic" and form_word_hit(title, w + "s") for w in words if w not in _TITLE_WEAK):
            continue
        if typ in _TITLE_SHAPES and not _TITLE_VACUUM.search(title):
            continue
        proved.add(typ)
    if _TITLE_FLOOR_MOP.search(title):
        proved.add("wet_clean")
    if _TITLE_CARPET.search(title):
        proved.add("carpet_cleaner")
    if "robot" in proved:  # a wet and dry robot is a robot
        proved -= {"wet_dry", "wet_clean"}
    elif "wet_dry" in proved and _TITLE_SHOP.search(title) and not _TITLE_TIE["wet_clean"].search(title):
        proved.discard("wet_clean")
    maybe = proved | {typ for typ, rx in _TITLE_HINTS.items() if rx.search(title)}
    # "Steam Mop" and "Robot Vacuum and Mop" are not floor washers.
    if proved & {"robot", "steam_mop"} and "wet_clean" not in proved:
        maybe.discard("wet_clean")
    return proved, maybe


def _settles(line, typ, others, brand=None):
    """True when the line says which of the title's types this is."""
    if brand == "shopvac":  # the brand name on its own does not make it a shop vac
        line = re.sub(r"(?i)(?<![a-z])shop[ -]?vac(?:®|™)?(?![a-z])", " ", line)
    def says(t):
        return bool(_TITLE_TIE[t].search(line)) if t in _TITLE_TIE else form_word_in(line, t)
    return says(typ) and not any(says(t) for t in others)


def _title_type_basis(doc, field, node, data, lines, codes, catalog, source_type, fails):
    """Check a type_basis whose type is read from the maker's title."""
    page, typ = doc.get("id") or "?", doc.get("type")
    n_code, n_settle = type_basis_title(node.get("loc"))
    if not _MAKER_SOURCE.match(str(source_type or "")):
        _fail(fails, page, field, "type_basis title rule needs the maker's own document")
    if n_settle == n_code or any(n is not None and not 1 <= n <= len(lines) for n in (n_code, n_settle)):
        _fail(fails, page, field, "type_basis line number is outside the extracted document")
        return
    import copycheck
    titles = maker_titles(data)
    folded = {_norm_ws(t) for t in titles}
    code_line = lines[n_code - 1]
    settle_line = lines[n_settle - 1] if n_settle else None
    if code_line != node.get("quote"):
        _fail(fails, page, field, "type_basis code line does not match the stored quote")
    for label, text in (("code", code_line), ("settling", settle_line)):
        if text is None:
            continue
        if heading_hits(data, text) or _norm_ws(text) in folded:
            _fail(fails, page, field, f"type_basis {label} line is a heading")
        if len(text.split()) > copycheck.QUOTE_FAIL:
            _fail(fails, page, field, f"type_basis {label} line is {len(text.split())} words (cap {copycheck.QUOTE_FAIL})")
    if not any(contains_code(code_line, c) for c in codes):
        _fail(fails, page, field, "type_basis code line does not contain the model code")
    proving = [t for t in titles if typ in title_types(t)[0]]
    if not proving:
        _fail(fails, page, field, f"type_basis title does not name the type {typ}")
        return
    value = _norm_ws(node.get("v")).casefold()
    if not value or not any(value in _norm_ws(t).casefold() for t in proving):
        _fail(fails, page, field, "type_basis value is not in the title")
    if n_settle and n_settle < heading_line(data):
        _fail(fails, page, field, "type_basis settling line stands above the page's own heading")
    _one_type(doc, field, titles, settle_line, fails)
    own = _page_codes(doc) or [c for c in codes if _code_token(c)]
    brand_codes = [code for _pid, code in (catalog or {}).get(doc.get("brand"), [])]
    patterns = brand_code_patterns(brand_codes)
    other_codes = other_brand_codes(doc, catalog)
    for title in titles:
        if codes_present(title, own):
            continue
        named = [c for c in other_codes if contains_code(title, c)] + sorted(foreign_model_tokens(title, patterns, own))
        if named and not any(contains_code(code_line, c) for c in named):
            _fail(fails, page, field, "type_basis title names another model that the code line does not list")
            break
    if settle_line is not None and _other_model_in(settle_line, own, other_codes, patterns) and not codes_present(settle_line, own):
        _fail(fails, page, field, "type_basis settling line names another model")


def heading_line(data):
    """The line of a web page's h1, or 0. Menus stand above it, and Dreame's describe its other machines
    ("30kPa Suction | Multi-Mop Switch") without being marked as menus."""
    if data[:4] == b"%PDF":
        return 0
    return next((k for k, (text, flags) in enumerate(dom_lint.index_document(data)[0], 1) if "h1" in flags and text.strip()), 0)


def _one_type(doc, field, titles, settle_line, fails):
    """Fail unless the titles fit this page's type alone, or the settling line says which type it is."""
    page, typ = doc.get("id") or "?", doc.get("type")
    # Every title counts, so a page title that says more than the h1 cannot be skipped.
    others = set().union(*(title_types(t)[1] for t in titles)) - {typ}
    if others & _TITLE_OUTRANKS and typ in _TITLE_SHAPES:
        _fail(fails, page, field, f"type_basis title names another machine ({', '.join(sorted(others & _TITLE_OUTRANKS))})")
    elif others and settle_line is None:
        _fail(fails, page, field, f"type_basis title also fits {', '.join(sorted(others))}; cite a line that settles it")
    elif others and not _settles(settle_line, typ, others, doc.get("brand")):
        _fail(fails, page, field, "type_basis settling line does not settle the type")


def _own_title_names_model(doc, field, node, data, catalog, source_type, fails):
    """Check a model_number, or the model half of a type_basis, whose quote is the title of the maker's own page."""
    page, model = doc.get("id") or "?", (doc.get("model_number") or {}).get("v")
    titles, quote = maker_titles(data), node.get("quote")
    if doc.get("kind") != "model" or source_type not in _OEM_OWN_SOURCE - {"oem_manual"} or data[:4] == b"%PDF":
        _fail(fails, page, field, "page title rule needs the maker's own product page")
        return False
    if quote not in titles:
        _fail(fails, page, field, "quote is not a title of the page")
        return False
    own = _page_codes(doc) or _codes(doc)
    others = other_brand_codes(doc, catalog)
    patterns = brand_code_patterns([code for _pid, code in (catalog or {}).get(doc.get("brand"), [])])
    if not names_exactly(quote, model, doc.get("brand")) or only_longer_name(_plain(quote), [model], others):
        _fail(fails, page, field, "page title does not name this exact model")
    if any(_other_model_in(_plain(t), own, others, patterns) for t in titles if not nickname(t, quote, own)):
        _fail(fails, page, field, "a title of the page names another model")
    return True


def _deebot_highlight(doc, field, node, data, lines, catalog, entry, fails):
    """A spec printed twice, in the robot's main heading and again in its visible feature list."""
    page = doc.get("id") or "?"
    model = str((doc.get("model_number") or {}).get("v") or "")
    slug = "-".join(model.lower().split())
    if (doc.get("brand") != "ecovacs" or doc.get("type") != "robot" or not re.fullmatch(r"DEEBOT [A-Z0-9 ]+", model)
            or entry.get("url") != "https://www.ecovacs.com/us/shop/deebot-robotic-vacuum-cleaner/" + slug):
        return _fail(fails, page, field, "a DEEBOT highlight needs this exact robot's US product page")
    if not _own_title_names_model(doc, field, node, data, catalog, entry.get("source_type"), fails):
        return
    h, m = map(int, re.fullmatch(r"line (\d+), DEEBOT highlight (\d+)", node["loc"]).groups())
    rows = dom_lint.index_document(data)[0]
    if (len(rows) != len(lines) or not 1 <= h < m <= min(h + 10, len(lines))
            or [i for i, row in enumerate(rows, 1) if "h1" in row[1]] != [h]
            or lines[h - 1] != node["quote"] or dom_lint.context_violation(set(rows[h - 1][1]), allow_own=True)
            or dom_lint.context_violation(set(rows[m - 1][1]), allow_own=False)):
        return _fail(fails, page, field, "expected the complete main heading and a visible highlight directly below")
    headings = [i for i in range(h, m) if any(re.fullmatch(r"h[1-6]", f) for f in rows[i][1])]
    if len(headings) != 1 or lines[headings[0]] != "Key Features" or set(rows[headings[0]][1]) != {"h2"}:
        return _fail(fails, page, field, "the feature must appear under the robot's Key Features heading")
    for i in range(h, m):
        if i == headings[0]:
            continue
        if (dom_lint.context_violation(set(rows[i][1]), allow_own=False)
                or re.search(r"(?i)\b(?:not|except|excluding|deebot|instead|unlike|versus|compared)\b", lines[i])):
            return _fail(fails, page, field, "another product, exclusion or unrelated content in the highlights")
    title = re.fullmatch(re.escape(model) + r" (?:Automated Vacuum Cleaner|Robot Vacuum(?: and Mop)?) "
                         r"\((\d{1,3}(?:,\d{3})+|\d+)Pa Suction, \d+(?:\.\d+)? inch Long Roller Mop(?:, BLAST)?\)", node["quote"])
    if title:
        if field == "specs.suction_pa" and node.get("unit") == "Pa" and str(node.get("v")) == title[1]:
            body = re.match(r"BLAST Cleaning System: (\d+)Pa suction\b", lines[m - 1], re.I)
            if body and body[1] == title[1].replace(",", ""):
                return
        if field == "specs.mopping" and node.get("v") == "Long Roller Mop" and not node.get("unit"):
            if re.match(r"OZMO ROLLER [\d.]+: \d+(?:\.\d+)? inch long roller mop\b", lines[m - 1], re.I):
                return
    _fail(fails, page, field, "heading and highlight must state the same suction or mop type")


class _BissellState(HTMLParser):
    """Only the product page's application state, never a match in arbitrary script text."""
    def __init__(self):
        super().__init__()
        self.blocks = []
        self.has_template = False
        self.active = False

    def handle_starttag(self, tag, attrs):
        if tag == "template":  # DOM extraction does not distinguish inert template text.
            self.has_template = True
        if tag == "script" and dict(attrs).get("id") == "mobify-data" and dict(attrs).get("type") == "application/json":
            self.blocks.append("")
            self.active = True

    def handle_data(self, text):
        if self.active:
            self.blocks[-1] += text

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False


def _bissell_upright(doc, node, data, lines, n, source):
    """The category of this exact finished machine in BISSELL's US product record."""
    code = str((doc.get("model_number") or {}).get("v"))
    address = series_lists._ADDRESS.fullmatch(str(source.get("url")))
    if (doc.get("kind") != "model" or doc.get("brand") != "bissell" or doc.get("type") != "upright"
            or source.get("source_type") != "oem_web" or not address or address[1] != code
            or node.get("quote") != "Upright Vacuums" or node.get("v") != node["quote"]):
        return False
    rows = dom_lint.index_document(data)[0]
    label = f"Model No. {code}"
    if (len(rows) != len(lines) or not 2 <= n <= len(lines) or lines[n - 1] != label or lines.count(label) != 1
            or [i for i, row in enumerate(rows, 1) if "h1" in row[1]] != [n - 1]
            or dom_lint.context_violation(rows[n - 2][1], allow_own=True)
            or dom_lint.context_violation(rows[n - 1][1], allow_own=False)):
        return False
    for title in maker_titles(data):
        numbers = re.findall(r"\b(?=[A-Z0-9]*[0-9])[A-Z0-9]{4,}\b(?:[-+][A-Z0-9]*)?", title, re.I)
        if _TITLE_PARTS.search(title) or title_types(title)[1] - {"upright"} or set(numbers) - {code}:
            return False
    state = _BissellState()
    state.feed(data.decode("utf-8", "replace"))
    state.close()
    if state.has_template:
        return False
    try:
        block, = state.blocks
        queries = json.loads(block, strict=False)["__PRELOADED_STATE__"]["__reactQuery"]["queries"]
        query, = [q for q in queries if q["queryKey"][3:4] == ["/products/"]]
        url_code, params = query["queryKey"][4:]
        product = query["state"]["data"]
        return (url_code == params["id"] == product["id"] == code and params["siteId"] == "bissell"
                and params["locale"] == "en-US" and params["currency"] == product["currency"] == "USD"
                and product["type"] == {"item": True}
                and product["c_productType"] == product["c_bissellProductType"] == "finishedgood"
                and product["primaryCategoryId"] in ("products-vacuums-uprightvacuumcleanerstest", "upright-vacuum-cleaners")
                and product["c_primaryCategoryDisplayName"] == node["quote"])
    except (ValueError, TypeError, KeyError):
        return False


def _own_title_type_basis(doc, field, node, data, lines, catalog, source_type, fails):
    """Check a type_basis whose quote is the title of the maker's own page for this model."""
    page, typ = doc.get("id") or "?", doc.get("type")
    n_settle, = own_title_loc(node.get("loc"))
    titles, quote = maker_titles(data), node.get("quote")
    if not _own_title_names_model(doc, field, node, data, catalog, source_type, fails):
        return
    import copycheck
    own = _page_codes(doc) or _codes(doc)
    others = other_brand_codes(doc, catalog)
    patterns = brand_code_patterns([code for _pid, code in (catalog or {}).get(doc.get("brand"), [])])
    if typ not in title_types(quote)[0]:
        _fail(fails, page, field, f"type_basis title does not name the type {typ}")
    value = _norm_ws(node.get("v")).casefold()
    if not value or value not in _norm_ws(quote).casefold():
        _fail(fails, page, field, "type_basis value is not in the title")
    settle_line = None
    if n_settle is not None:
        issue = dom_lint.split_dom_violation(data, lines, [n_settle], False)
        if issue:
            _fail(fails, page, field, issue)
            return
        settle_line = lines[n_settle - 1]
        if heading_hits(data, settle_line) or len(settle_line.split()) > copycheck.QUOTE_FAIL:
            _fail(fails, page, field, "type_basis settling line is a heading or too long")
        if _other_model_in(settle_line, own, others, patterns) and not codes_present(settle_line, own):
            _fail(fails, page, field, "type_basis settling line names another model")
        if n_settle < heading_line(data):
            _fail(fails, page, field, "type_basis settling line stands above the page's own heading")
    _one_type(doc, field, titles, settle_line, fails)


def _context_issue(doc, data, lines, quote, node, catalog, reg, sid, own_cache, split_pair):
    """DOM hold, or a PDF loc line that is not the extracted line."""
    if data[:4] == b"%PDF":
        return dom_lint.pdf_loc_issue(data, lines, quote, node.get("loc"))
    if sid not in own_cache:
        entry = reg.get(sid)
        source_type = entry.get("source_type") if isinstance(entry, dict) else None
        own_cache[sid] = _own_model_page(doc, data, lines, catalog, source_type)
    if split_pair:
        return dom_lint.split_dom_violation(data, lines, split_pair, own_cache[sid])
    titled = type_basis_title(node.get("loc"))
    if titled:
        return dom_lint.split_dom_violation(data, lines, [n for n in titled if n], own_cache[sid])
    return dom_lint.dom_violation(data, quote, allow_own=own_cache[sid], loc=node.get("loc"))


def downgrade_only(doc, base_doc):
    """True when the page differs from its merge-base only by claims newly marked doubtful.

    Marked means conf goes from high or medium to low and the note starts "Doubtful:" with a reason.
    Any other difference, in any field, returns False and the page gets the full check.
    """
    marked = 0

    def same(new, old):
        nonlocal marked
        if isinstance(new, dict) and isinstance(old, dict):
            keys = set(new) | set(old)
            if (old.get("conf") in ("high", "medium") and new.get("conf") == "low" and "quote" in old
                    and re.match(r"Doubtful: \S", str(new.get("note") or ""))):
                marked += 1
                keys -= {"conf", "note"}
            return all(k in new and k in old and same(new[k], old[k]) for k in keys)
        if isinstance(new, list) and isinstance(old, list):
            return len(new) == len(old) and all(same(a, b) for a, b in zip(new, old))
        return type(new) is type(old) and new == old

    return isinstance(base_doc, dict) and same(doc, base_doc) and marked > 0


def type_left_open(doc, base_doc):
    """True when a Tier B page keeps a type that its note already calls the editor's call, not the maker's word.

    Nobody claims proof for such a type, so it does not stop another part of the page from being corrected. It has to be
    the very same claim and type as before. A new page, a changed type or a Tier A page still needs a line that states the type."""
    basis = doc.get("type_basis")
    return (doc.get("tier") == "B" and isinstance(base_doc, dict) and base_doc.get("tier") == "B" and isinstance(basis, dict)
            and basis == base_doc.get("type_basis") and doc.get("type") == base_doc.get("type")
            and "editor's call" in str(basis.get("note") or ""))


def type_corrected(doc, base_doc, fails, members=None):
    """True when a changed type is evidenced. Call after the page's own quotes are checked."""
    if doc.get("kind") == "family":
        listed = doc.get("models") or []
        found = [(members or {}).get(m) for m in listed]
        return bool(listed) and all(isinstance(m, dict) and m.get("type") == doc.get("type") for m in found) and any(
            isinstance(m.get("type_basis"), dict) and not any(f[0] == m.get("id") and f[1] == "type_basis" for f in fails)
            and m.get("id") in (members or {}).get("_corrected", ()) for m in found)
    basis = doc.get("type_basis")
    return (isinstance(basis, dict) and basis != base_doc.get("type_basis")
            and not any(f[0] == doc.get("id") and f[1] == "type_basis" for f in fails))


def _cites(node):
    if isinstance(node, dict):
        return bool(node.get("src")) or any(_cites(v) for v in node.values())
    return isinstance(node, list) and any(_cites(v) for v in node)


def check_page(doc, reg, cache, fails, base_doc=None, catalog=None, strict_dom=False, members=None):
    page = doc.get("id") or "?"
    if downgrade_only(doc, base_doc):
        return
    for group in ("consumables", "parts", "attachments"):
        # An entry already on the merge-base page is not failed, so an old one does not block an unrelated fix.
        old = (base_doc or {}).get(group) or []
        for i, entry in enumerate(doc.get(group) or []):
            if not _cites(entry) and entry not in old:
                _fail(fails, page, f"{group}[{i}]", "entry cites no source")
    codes = _codes(doc)
    quotes = []
    _walk_quotes(doc, "", quotes)
    line_cache = {}
    base_aliases = _base_alias_identities(base_doc)
    base_quotes = None if strict_dom else _base_quote_keys(base_doc)
    own_cache = {}

    def lines_for(sid):
        if sid in line_cache:
            return line_cache[sid]
        entry = reg.get(sid)
        if not isinstance(entry, dict) or not entry.get("sha256"):
            line_cache[sid] = None
            return None
        data = evidence_bytes(entry["sha256"], cache)
        if data is None:
            line_cache[sid] = None
            return None
        got = extract_lines(data)
        line_cache[sid] = (data, got)
        return line_cache[sid]

    cited = set()
    for field, node in quotes:
        sid = node.get("src")
        if isinstance(sid, str):
            cited.add(sid)
        quote = node.get("quote")
        if not isinstance(quote, str):
            _fail(fails, page, field, "quote is not text")
            continue
        if field == "type_basis" and type_left_open(doc, base_doc):
            continue
        if _SYNTH.search(quote):
            _fail(fails, page, field, "quote contains a synthesized label")
        if not isinstance(sid, str) or sid not in reg:
            _fail(fails, page, field, f"bytes for source {sid} not found")
            continue
        got = lines_for(sid)
        if got is None:
            _fail(fails, page, field, f"bytes for source {sid} not found")
            continue
        data, lines = got
        if supply_rows.supply_loc(node.get("loc")):
            reason = supply_rows.problem(field, node, doc, sid, reg[sid], data)
            if reason:
                _fail(fails, page, field, reason)
            continue
        if irobot_articles.article_loc(node.get("loc")):
            reason = irobot_articles.problem(field, node, doc, reg, lines_for)
            if reason:
                _fail(fails, page, field, reason)
            continue
        if field.startswith("specs.") and doc.get("kind") == "model" and spec_rows.row_loc(node.get("loc")):
            own = _page_codes(doc) or [c for c in codes if _code_token(c)]
            brand_codes = [code for _pid, code in (catalog or {}).get(doc.get("brand"), [])]
            for reason in spec_rows.problems(field, node, doc.get("type"), data, lines, dom_lint.index_document(data)[0], own,
                                             other_brand_codes(doc, catalog), brand_code_patterns(brand_codes),
                                             (reg.get(sid) or {}).get("source_type")):
                _fail(fails, page, field, reason)
            continue
        part = spec_rows.PART_FIELD.match(field)
        if (field.startswith("specs.") or part) and doc.get("kind") == "model" and spec_rows.address_loc(node.get("loc")):
            own = _page_codes(doc) or [c for c in codes if _code_token(c)]
            brand_codes = [code for _pid, code in (catalog or {}).get(doc.get("brand"), [])]
            listed = {**spec_rows.store_page(doc, sid, reg, lambda key: (lines_for(key) or (None,))[0]), **spec_rows.title_page(doc, data)}
            entry = doc[part[1]][int(part[2])] if part else {}
            for reason in spec_rows.address_problems(field, node, entry.get("kind") or entry.get("category") if part else doc.get("type"), data, lines, dom_lint.index_document(data)[0], own,
                                                     other_brand_codes(doc, catalog), brand_code_patterns(brand_codes),
                                                     (reg.get(sid) or {}).get("source_type"), listed):
                _fail(fails, page, field, reason)
            continue
        if box_list.box_loc(node.get("loc")):
            own = _page_codes(doc) or [c for c in codes if _code_token(c)]
            brand_codes = [code for _pid, code in (catalog or {}).get(doc.get("brand"), [])]
            for reason in box_list.problems(field, node, data, lines, dom_lint.index_document(data)[0], own,
                                            other_brand_codes(doc, catalog), brand_code_patterns(brand_codes),
                                            sid, (reg.get(sid) or {}).get("source_type"), doc.get("brand")):
                _fail(fails, page, field, reason)
            continue
        if page_answers.answer_loc(node.get("loc")):
            own = _page_codes(doc) or [c for c in codes if _code_token(c)]
            brand_codes = [code for _pid, code in (catalog or {}).get(doc.get("brand"), [])]
            for reason in page_answers.problems(field, node, doc, data, lines, dom_lint.index_document(data)[0], own,
                                                other_brand_codes(doc, catalog), brand_code_patterns(brand_codes),
                                                (reg.get(sid) or {}).get("source_type"), (reg.get(sid) or {}).get("url")):
                _fail(fails, page, field, reason)
            continue
        if accessory_cards.card_loc(node.get("loc")):
            for reason in accessory_cards.problems(field, node, doc, data, sid, (reg.get(sid) or {}).get("source_type")):
                _fail(fails, page, field, reason)
            continue
        if fit_cards.card_loc(node.get("loc")):
            for reason in fit_cards.problems(field, node, doc, data, lines, dom_lint.index_document(data)[0], sid, (reg.get(sid) or {}).get("source_type")):
                _fail(fails, page, field, reason)
            continue
        if part_pages.fit_loc(node.get("loc")):
            for reason in part_pages.problems(field, node, doc, data, lines, dom_lint.index_document(data)[0],
                                              other_brand_codes(doc, catalog), sid, (reg.get(sid) or {}).get("source_type")):
                _fail(fails, page, field, reason)
            continue
        if device_lists.device_loc(node.get("loc")):
            for reason in device_lists.problems(field, node, doc, data, lines, dom_lint.index_document(data)[0], other_brand_codes(doc, catalog),
                                                (reg.get(sid) or {}).get("url"), (reg.get(sid) or {}).get("source_type")):
                _fail(fails, page, field, reason)
            continue
        if series_lists.series_loc(node.get("loc")):
            for reason in series_lists.problems(field, node, doc, data, lines, dom_lint.index_document(data)[0], other_brand_codes(doc, catalog),
                                                (reg.get(sid) or {}).get("url"), (reg.get(sid) or {}).get("source_type")):
                _fail(fails, page, field, reason)
            continue
        if name_lists.name_loc(node.get("loc")):
            for reason in name_lists.problems(field, node, doc, data, lines, dom_lint.index_document(data)[0], other_brand_codes(doc, catalog),
                                              (reg.get(sid) or {}).get("url"), (reg.get(sid) or {}).get("source_type")):
                _fail(fails, page, field, reason)
            continue
        if model_lists.is_list(sid, doc.get("brand")):
            for reason in model_lists.problems(field, node, doc, data, lines, dom_lint.index_document(data)[0], (reg.get(sid) or {}).get("source_type")):
                _fail(fails, page, field, reason)
            continue
        if attribute_rows.location(node.get("loc")):
            listed = spec_rows.store_page(doc, sid, reg, lambda key: (lines_for(key) or (None,))[0])
            why = attribute_rows.problem(field, node, doc, data, lines, reg[sid], listed)
            if why:
                _fail(fails, page, field, why)
            continue
        if store_records.record_loc(node.get("loc")):
            for reason in store_records.problems(field, node, doc, data, sid, (reg.get(sid) or {}).get("source_type")):
                _fail(fails, page, field, reason)
            continue
        if product_data.row_loc(node.get("loc")) and doc.get("kind") == "model":
            own = _page_codes(doc) or [c for c in codes if _code_token(c)]
            brand_codes = [code for _pid, code in (catalog or {}).get(doc.get("brand"), [])]
            for reason in product_data.problems(field, node, doc, data, own, other_brand_codes(doc, catalog),
                                                brand_code_patterns(brand_codes), sid, (reg.get(sid) or {}).get("source_type")):
                _fail(fails, page, field, reason)
            continue
        if re.fullmatch(r"line \d+, DEEBOT highlight \d+", str(node.get("loc"))):
            _deebot_highlight(doc, field, node, data, lines, catalog, reg.get(sid) or {}, fails)
            continue
        if field == "model_number" and node.get("loc") == "page title":
            _own_title_names_model(doc, field, node, data, catalog, (reg.get(sid) or {}).get("source_type"), fails)
            continue
        category = re.fullmatch(r"product data category, model line (\d+)", str(node.get("loc")))
        if category:
            if field != "type_basis" or not _bissell_upright(doc, node, data, lines, int(category[1]), reg[sid]):
                _fail(fails, page, field, "BISSELL product category does not prove this exact upright model")
            continue
        if field == "type_basis" and own_title_loc(node.get("loc")):
            _own_title_type_basis(doc, field, node, data, lines, catalog, (reg.get(sid) or {}).get("source_type"), fails)
            continue
        if quote not in lines:
            _fail(fails, page, field, f"quote is not a full line of source {sid}")
        split_pair = None
        if field == "type_basis" or field.endswith(".type_basis"):
            split_pair = type_basis_pair(node.get("loc"))
            if split_pair:
                _split_type_basis(doc, field, node, data, lines, codes, catalog, fails,
                                  (reg.get(sid) or {}).get("source_type"))
            elif type_basis_title(node.get("loc")):
                _title_type_basis(doc, field, node, data, lines, codes, catalog,
                                  (reg.get(sid) or {}).get("source_type"), fails)
            else:
                heads = heading_hits(data, quote)
                if heads:
                    _fail(fails, page, field, "type_basis line is a heading (" + ", ".join(heads) + ")")
                else:
                    typ = doc.get("type")
                    if not any(contains_code(quote, c) for c in codes) or not form_word_in(quote, typ):
                        _fail(fails, page, field, f"type_basis line does not contain the model code and a form word for type {typ}")
        if field in ("model_number", "type_basis") and doc.get("kind") == "model" and only_longer_name(
                quote, _page_codes(doc) or [c for c in codes if _code_token(c)], other_brand_codes(doc, catalog)):
            _fail(fails, page, field, "quote names a longer model, not this one")
        spec_field = field.startswith("specs.") or ".specs." in field
        if spec_field and not any(contains_code(quote, c) for c in codes):
            # Both exceptions still require one complete line. Neither applies to type_basis.
            own = _page_codes(doc) or [c for c in codes if _code_token(c)]
            patterns = brand_code_patterns([code for _pid, code in (catalog or {}).get(doc.get("brand"), [])])
            others = other_brand_codes(doc, catalog)
            confirmed = data[:4] == b"%PDF" and (page, sid) in one_model_documents()
            allowed = (
                quote in lines
                and not heading_hits(data, quote)
                and (single_model_document(data, lines, own, others, patterns)
                     or confirmed and not _other_model_in(quote, own, others, patterns)
                     or data.startswith(b"%PDF") and shared_ratings.supports(doc, field, node, reg[sid], lines))
            )
            if not allowed:
                _fail(fails, page, field, "spec quote does not contain the model code")
        if base_quotes is None or _quote_loc_key(node) not in base_quotes:
            issue = _context_issue(doc, data, lines, quote, node, catalog, reg, sid, own_cache, split_pair)
            if issue:
                _fail(fails, page, field, issue)
        if _is_alias_field(field):
            # Heading + Item# is an acceptance path next to same-line evidence.
            # Aliases already on the merge-base page are not failed; see
            # reports/alias-evidence-gaps-2026-12-04.md.
            ident = _alias_identity(node)
            if base_aliases is not None and ident in base_aliases:
                continue
            alias = node.get("v")
            model_codes = [str(c) for c in codes if _code_token(c)]
            patterns = brand_code_patterns([code for _pid, code in (catalog or {}).get(doc.get("brand"), [])])
            confirmed = data[:4] == b"%PDF" and (page, sid) in one_model_documents()
            if not alias_evidence(data, lines, alias, model_codes, patterns) and not (
                    confirmed and one_model_alias_evidence(
                        lines, quote, alias, str((doc.get("model_number") or {}).get("v") or ""),
                        _page_codes(doc), other_brand_codes(doc, catalog), patterns)) and not (
                    manual_models.linked_model_row(doc, sid, reg, lines_for, alias, quote)):
                _fail(fails, page, field, "alias is not evidenced by the model code")
    if doc.get("kind") == "model":
        named = list(dict.fromkeys([str(c) for c in codes] + _page_codes(doc)))
        used = {}
        for field, node in quotes:
            if manual_models.FIELD.match(field) and isinstance(node.get("src"), str):
                used.setdefault(node["src"], field)
        for sid, field in used.items():
            reason = manual_models.problem(doc, sid, reg, lines_for, named)
            if reason:
                _fail(fails, page, field, reason)
    quoted = {n.get("src") for _f, n in quotes if isinstance(n.get("src"), str)}
    base_sources = set()
    if isinstance(base_doc, dict):
        base_sources = {s for s in (base_doc.get("sources") or []) if isinstance(s, str)}
    for sid in doc.get("sources") or []:
        if isinstance(sid, str):
            cited.add(sid)
    for sid in sorted(cited):
        if sid not in reg or evidence_bytes((reg.get(sid) or {}).get("sha256"), cache) is None:
            # Quote fields already reported a missing source. Report a sources-list entry once
            # when no quote on this page cited it.
            if sid in quoted:
                continue
            # A key this same page already listed, and that no claim quotes, stays as provenance.
            # Its bytes may be absent. base_sources is only that page's merge-base blob: a missing
            # blob, a key listed on another page, a worktree file, and the environment do not
            # exempt. A key this pull request adds still needs its bytes.
            if sid in base_sources:
                continue
            _fail(fails, page, "sources", f"bytes for source {sid} not found")
    if base_doc is not None:
        corrected = False
        for key in ("type", "subtype"):
            old = base_doc.get(key)
            # `unknown` is the Tier C placeholder (schema forbids it on A/B). Replacing it
            # with a real type is the promotion. A mapped type such as robot or upright stays locked.
            if old not in (None, "", "unknown") and doc.get(key) != old:
                if key == "type" and doc.get(key) and type_corrected(doc, base_doc, fails, members):
                    if members is not None and doc.get("kind") == "model":
                        members.setdefault("_corrected", set()).add(page)
                    corrected = True
                    continue
                if (key == "subtype" and corrected and not doc.get(key)
                        and old not in SUBTYPES.get(doc.get("type"), ())):
                    continue
                _fail(fails, page, key, f"lost {key} {old}")


def changed_pages(root, base):
    r = _git_text(
        root, ["diff", "--name-only", "--diff-filter=ACMR", base, "HEAD", "--", "data/models", "data/families"])
    if r.returncode != 0:
        raise SystemExit((r.stderr or "").strip() or "git diff failed")
    out = []
    for rel in r.stdout.splitlines():
        if rel.endswith((".yaml", ".yml")):
            out.append(rel)
    return out


def _show(root, rev, rel):
    """Blob bytes at rev, or None when that path has no blob. The worktree is not a fallback."""
    r = _git_bytes(root, ["cat-file", "-e", f"{rev}:{rel}"])
    if r.returncode != 0:
        return None
    return _git_bytes(root, ["show", f"{rev}:{rel}"], check=True).stdout


def snapshot_sources(root, rev, dest):
    """Materialize the source registry at rev into dest (monolith or shards, plus sources-auto)."""
    r = _git_text(
        root, ["ls-tree", "-r", "--name-only", rev, "--", "data/sources.yaml", "data/sources", "data/sources-auto"])
    if r.returncode != 0:
        raise SystemExit((r.stderr or "").strip() or "git ls-tree failed")
    for rel in r.stdout.splitlines():
        if not rel or rel.endswith("/"):
            continue
        data = _git_bytes(root, ["show", f"{rev}:{rel}"], check=True).stdout
        path = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)


def cited_in_tree(root):
    cited = set()

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("src"), str):
                cited.add(node["src"])
            srcs = node.get("sources")
            if isinstance(srcs, list):
                cited.update(s for s in srcs if isinstance(s, str))
            for val in node.values():
                walk(val)
        elif isinstance(node, list):
            for val in node:
                walk(val)

    data = os.path.join(root, "data")
    for dirpath, dirnames, filenames in os.walk(data):
        base = os.path.basename(dirpath)
        if base in ("sources", "sources-auto"):
            dirnames[:] = []
            continue
        for name in filenames:
            if not name.endswith((".yaml", ".yml")) or name in ("sources.yaml", "source-archives.yaml"):
                continue
            try:
                doc = yaml.safe_load(open(os.path.join(dirpath, name), encoding="utf-8"))
            except Exception:
                continue
            walk(doc)
    return cited


def check_sources(head, base_reg, fails):
    base_keys = set(base_reg)
    head_keys = set(head)
    for key in sorted(base_keys - head_keys):
        _fail(fails, "sources", key, "sources data is not main's entries plus appended keys only (dropped)")
    for key in sorted(base_keys & head_keys):
        if head[key] != base_reg[key]:
            _fail(fails, "sources", key, "sources data is not main's entries plus appended keys only (changed)")
    collisions = sources.sha_collisions(head)
    by_key = {}
    for sha, keys in collisions.items():
        for key in keys:
            by_key.setdefault(key, []).append((sha, keys))
    return head_keys - base_keys, by_key


def check_appended(root, appended, by_key, fails):
    if not appended:
        return
    cited = cited_in_tree(root)
    for key in sorted(appended):
        if key not in cited:
            _fail(fails, "sources", key, "appended source is cited by no page")
        for sha, keys in by_key.get(key, []):
            others = [k for k in keys if k != key]
            _fail(fails, "sources", key, f"sha256 {sha} already registered under {', '.join(others)}")


def family_paths(root, doc):
    """Family files for a model page (its `family:` id) or the page itself when it is a family."""
    paths = []
    ident = doc.get("id")
    if doc.get("kind") == "family" and ident:
        paths.append(os.path.join(root, "data", "families", doc.get("brand") or "", ident + ".yaml"))
    fam = doc.get("family")
    if isinstance(fam, str) and fam:
        hits = []
        base = os.path.join(root, "data", "families")
        if os.path.isdir(base):
            for brand in os.listdir(base):
                cand = os.path.join(base, brand, fam + ".yaml")
                if os.path.isfile(cand):
                    hits.append(cand)
        paths.extend(hits)
    return paths


def restore_file(root, base, rel_or_abs):
    rel = rel_or_abs
    if os.path.isabs(rel):
        rel = os.path.relpath(rel, root)
    data = _show(root, base, rel)
    path = os.path.join(root, rel)
    if data is None:
        if os.path.isfile(path):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def load_doc(path):
    if not os.path.isfile(path):
        return None
    return yaml.safe_load(open(path, encoding="utf-8")) or {}


def collect(root, base, strict_dom=False):
    fails = []
    cache = {}
    reg = sources.load_sources(root, include_auto=True)
    snap = tempfile.mkdtemp(prefix="vw-src-base-")
    try:
        snapshot_sources(root, base, snap)
        base_reg = sources.load_sources(snap, include_auto=True)
    finally:
        shutil.rmtree(snap, ignore_errors=True)
    appended, by_key = check_sources(reg, base_reg, fails)
    changed = changed_pages(root, base)
    catalog = load_brand_catalog(root) if changed else {}
    pages = []
    # Models first: a family's type can only follow a model whose correction has already passed.
    members = {}
    for rel in sorted(changed, key=lambda r: not r.startswith("data/models/")):
        path = os.path.join(root, rel)
        doc = load_doc(path)
        if not isinstance(doc, dict) or doc.get("kind") not in ("model", "family"):
            continue
        # Same-page sources at the merge-base. No blob, or a blob that is not a mapping, does not exempt.
        raw = _show(root, base, rel)
        base_doc = yaml.safe_load(raw) if raw else None
        if doc["kind"] == "model":
            members[doc.get("id")] = doc
        else:
            for mid in doc.get("models") or []:
                if mid not in members:
                    members[mid] = load_doc(os.path.join(root, "data", "models", str(doc.get("brand")), f"{mid}.yaml"))
        check_page(doc, reg, cache, fails, base_doc if isinstance(base_doc, dict) else None, catalog,
                   strict_dom=strict_dom, members=members)
        pages.append((rel, doc))
    check_appended(root, appended, by_key, fails)
    return fails, pages


def drop_failing(root, base, fails, pages):
    restore_rels = set()
    for rel, doc in pages:
        page = doc.get("id")
        if not any(f[0] == page for f in fails):
            continue
        restore_rels.add(rel)
        for fam in family_paths(root, doc):
            restore_rels.add(os.path.relpath(fam, root))
    for rel in sorted(restore_rels):
        restore_file(root, base, rel)
    # Appended keys are those head had and main did not. Recompute against the restored tree.
    snap = tempfile.mkdtemp(prefix="vw-src-base-")
    try:
        snapshot_sources(root, base, snap)
        base_reg = sources.load_sources(snap, include_auto=True)
    finally:
        shutil.rmtree(snap, ignore_errors=True)
    head = sources.load_sources(root, include_auto=True)
    appended = set(head) - set(base_reg)
    cited = cited_in_tree(root)
    sources.delete_keys(sorted(k for k in appended if k not in cited), root)


def emit(fails):
    for page, field, reason in fails:
        print(f"{page}\t{field}\t{reason}")
    return 1 if fails else 0


def run(drop=False, strict_dom=False):
    root = git_root()
    base = merge_base(root)
    fails, pages = collect(root, base, strict_dom=strict_dom)
    if drop and fails:
        drop_failing(root, base, fails, pages)
        fails, _pages = collect(root, base, strict_dom=strict_dom)
    return emit(fails)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _claim(v, src, quote):
    return {"v": v, "src": src, "loc": "line", "quote": quote, "conf": "high"}


def _model(ident, quote, src, **extra):
    doc = {
        "kind": "model", "tier": "A", "id": ident, "brand": "acme", "name": ident,
        "model_number": _claim("ZX9", src, quote),
        "type": "upright", "status": "partial", "sources": [src],
    }
    doc.update(extra)
    return doc


def _write_yaml(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(doc, f, sort_keys=False, allow_unicode=True, width=10**6)


def _git(cwd, env, *args):
    subprocess.check_call(["git", *args], cwd=cwd, env=env)


def selftest():
    """Fixtures for (a) line equality, (b) missing bytes, (c) type_basis, (d) spec code,
    (e) lost type/subtype, (f) appended and edited sources, (g) synthesized labels, plus a PDF line
    and the single-model spec exception (pass, header-only pass, body other-model fail,
    multi-model sheet fail, heading fail, a second code that has no page, and unregistered
    SKUs VC-7999V, VC-H99, VC-U999V, and VC-RL99V). A split type_basis (`lines N and M`)
    passes when the code line and the form line are separate, including a form line of
    exactly 40 words, and fails when the form line names another model, the one-model
    guard fails, the form line is over 40 words, or the form line is a heading.
    A one-line type_basis is unchanged. Every filed Samsung model code and alias
    must tokenize as one code. Unit tests cover the PDF Title single-model path, alias
    evidence (same-line pass, primary-heading pass, and each guard rejection), DOM
    context holds, the h1 and spec-table own-page allowance, and PDF loc line numbers.
    Provenance: (1) a main-listed key with no quote passes,
    (2) a main-listed key that is quoted fails without bytes, (3) a key that only another page
    lists fails, (4) a key the branch adds fails. A missing merge-base is an error. A missing
    base blob, a worktree file, and env vars do not grant the exemption."""
    import test_alias_quotes
    import test_dom_lint
    import test_manual_models
    import test_title_type
    if test_alias_quotes.run() != 0:
        print("SELFTEST alias and PDF title unit tests failed")
        return 1
    if test_dom_lint.run() != 0:
        print("SELFTEST DOM and PDF loc unit tests failed")
        return 1
    if test_manual_models.run() != 0:
        print("SELFTEST manual coverage unit tests failed")
        return 1
    if test_title_type.run() != 0:
        print("SELFTEST maker title type unit tests failed")
        return 1
    # Spot cleaner can mean detergent. Require an explicit name for the machine.
    if (not form_word_in("ZX9 Portable Spot Cleaning Machine", "carpet_cleaner")
            or form_word_in("ZX9 portable spot cleaner", "carpet_cleaner")
            or form_word_in("ZX9 portable spot cleaning solution", "carpet_cleaner")
            or form_word_in("ZX9 spot cleaning", "carpet_cleaner")
            or form_word_in("ZX9 Portable Spot Cleaning MachineXL", "carpet_cleaner")
            or form_word_in("ZX9 Portable Spot Cleaning Machine", "wet_clean")):
        print("SELFTEST portable spot cleaning machine form-word matching failed")
        return 1
    # Turkish covers. "Dik Süpürge" is printed for uprights and for cordless sticks, so it proves neither,
    # and "Elektrikli Süpürge" is any electric vacuum. A wet-dry hand vac is a hand vac.
    turkish = {
        "Şarjlı El Süpürgesi": "handheld", "Islak-Kuru El Süpürgesi   BKK 1180 Y": "handheld",
        "Elektrikli Çubuk Süpürge": "stick", "Islak / Kuru Elektrik Süpürgesi": "wet_dry",
        "Halı Yıkama Makinesi": "carpet_cleaner", "Şarjlı Dik Süpürge": None, "Elektrikli Süpürge": None,
        "Islak ve kuru temizlik": None, "Halı yıkama": None,
    }
    for line, want in turkish.items():
        if [typ for typ in FORM_WORDS if form_word_in(line, typ)] != ([want] if want else []):
            print(f"SELFTEST Turkish form-word matching failed on {line!r}")
            return 1
    # A mattress tool or a surface recommendation does not identify a dedicated machine.
    if (not form_word_in("ZX9 is a dedicated mattress vacuum", "mattress_vacuum")
            or not form_word_in("Dedicated mattress vacuums like ZX9", "mattress_vacuum")
            or form_word_in("ZX9 vacuum for mattresses", "mattress_vacuum")
            or form_word_in("ZX9 mattress vacuum attachment", "mattress_vacuum")
            or form_word_in("ZX9 dedicated mattress vacuumsXL", "mattress_vacuum")
            or form_word_in("ZX9 dedicated mattress vacuum", "handheld")):
        print("SELFTEST mattress vacuum form-word matching failed")
        return 1
    # A generic dustpan or a touchless vacuum alone does not establish this machine type.
    if (not form_word_in("ZX9 Touchless Vacuum Dustpan", "vacuum_dustpan")
            or not form_word_in("Touchless vacuum dustpans like the ZX9", "vacuum_dustpan")
            or form_word_in("ZX9 dustpan and brush", "vacuum_dustpan")
            or form_word_in("ZX9 touchless vacuum", "vacuum_dustpan")
            or form_word_in("ZX9 touchless vacuum dustpansXL", "vacuum_dustpan")
            or form_word_in("ZX9 Touchless Vacuum Dustpan", "canister")):
        print("SELFTEST vacuum dustpan form-word matching failed")
        return 1
    # The ampersand spelling is already supported for wet_dry shop vacs.
    # It must not force a floor washer into a different type or lose its subtype.
    if (not form_word_in("ZX9 Wet & Dry Vacuum Cleaner", "wet_clean")
            or form_word_in("ZX9 wet & drying", "wet_clean")
            or form_word_in("ZX9 Wet & Dry Vacuum Cleaner", "stick")):
        print("SELFTEST wet & dry form-word matching failed")
        return 1
    if type_basis_pair("line") is not None or type_basis_pair("line 12") is not None or type_basis_pair("p.1") is not None:
        print("SELFTEST single-line loc was parsed as a pair")
        return 1
    if type_basis_pair("lines 2 and 5") != (2, 5) or type_basis_pair("lines 2 and 5 extra") is not None:
        print("SELFTEST pair loc did not parse")
        return 1
    gaps = untokenized_registry_codes(
        git_root(), "samsung",
        ("VC-U314V", "VC-S112V", "VC-RL50V", "VC-RA50V", "VC-RL50V/RA50V"))
    if gaps:
        print("SELFTEST registry codes that do not tokenize:", gaps)
        return 1
    html = b"""<html><head>
<title>ZX9 Upright</title>
<meta property="og:title" content="OG ZX9 Upright Vacuum">
</head><body>
<h1>H1 ZX9 Upright Vacuum</h1>
<h2>Overview</h2>
<h4>H4 ZX9 Upright Vacuum</h4>
<p>Model ZX9 upright vacuum cleaner</p>
<p>Rated Power: 400W for ZX9</p>
<p>Rated Power: 400W</p>
<p>This upright vacuum is heavy</p>
<p>ZX9 serial plate</p>
<p>sku: ZX9 upright vacuum</p>
<p>Model 501 upright vacuum</p>
<p>Rated Power: 400W for 5010</p>
<p>Model AR-51 upright vacuum</p>
<p>AR 51 upright vacuum</p>
</body></html>"""
    stream = "BT /F1 12 Tf 72 120 Td (ZX9 upright vacuum) Tj ET\n"
    pdf = f"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj
4 0 obj<</Length {len(stream)}>>stream
{stream}endstream
endobj
5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj
trailer<</Root 1 0 R>>
%%EOF
""".encode()
    lines = extract_lines(html)
    def line_has(fragment):
        hits = [ln for ln in lines if fragment in ln]
        if len(hits) != 1:
            raise SystemExit(f"selftest fixture line {fragment!r} matched {hits!r}")
        return hits[0]
    ok = line_has("Model ZX9 upright")
    power = line_has("400W for ZX9")
    power_nocode = next(ln for ln in lines if ln == "Rated Power: 400W")
    h1 = line_has("H1 ZX9")
    h2 = line_has("Overview")
    no_code = line_has("This upright vacuum is heavy")
    no_form = line_has("ZX9 serial plate")
    sku_line = line_has("sku: ZX9")
    h4 = line_has("H4 ZX9")
    line_501 = line_has("Model 501 upright")
    line_5010 = line_has("400W for 5010")
    line_hyphen = line_has("AR-51")
    line_space = line_has("AR 51 upright")
    pdf_lines = extract_lines(pdf)
    pdf_line = next(ln for ln in pdf_lines if "ZX9 upright vacuum" in ln)
    single_html = b"""<html><head><title>ZX9 only</title></head><body>
<p>Model ZX9 upright vacuum cleaner</p>
<p>Weight 4 kg</p>
</body></html>"""
    header_html = b"""<html><head><title>Specifications</title></head><body>
<p>Model ZX9 upright vacuum cleaner</p>
<p>Weight 4 kg</p>
</body></html>"""
    fillers = "\n".join(f"<p>Filler note {i}</p>" for i in range(1, 13))
    body_html = f"""<html><head><title>ZX9 only</title></head><body>
<p>Model ZX9 upright vacuum cleaner</p>
<p>Weight 4 kg</p>
{fillers}
<p>Also see ZX8</p>
</body></html>""".encode()
    multi_html = b"""<html><head><title>ZX9 and ZX8 sheet</title></head><body>
<p>Model ZX9 upright vacuum cleaner</p>
<p>Model ZX8 upright vacuum cleaner</p>
<p>Weight 4 kg</p>
</body></html>"""
    headspec_html = b"""<html><head><title>ZX9 only</title></head><body>
<h1>Weight 4 kg</h1>
<p>Model ZX9 upright vacuum cleaner</p>
</body></html>"""
    # ZX7 matches the ZX-plus-digits pattern learned from ZX9, and it has no page.
    orphan_html = f"""<html><head><title>ZX9 only</title></head><body>
<p>Model ZX9 upright vacuum cleaner</p>
<p>Weight 4 kg</p>
{fillers}
<p>Also see ZX7</p>
</body></html>""".encode()
    # VC13M2510W teaches the VC SKU prefix. VC-7999V and VC-H99 have no page.
    vc_html = b"""<html><head><title>VC13M2510W</title></head><body>
<p>Model VC13M2510W upright vacuum cleaner</p>
</body></html>"""
    hyphen_html = f"""<html><head><title>ZX9 only</title></head><body>
<p>Model ZX9 upright vacuum cleaner</p>
<p>Weight 4 kg</p>
{fillers}
<p>Also see VC-7999V</p>
</body></html>""".encode()
    letter_html = f"""<html><head><title>ZX9 only</title></head><body>
<p>Model ZX9 upright vacuum cleaner</p>
<p>Weight 4 kg</p>
{fillers}
<p>Also see VC-H99</p>
</body></html>""".encode()
    # VC-U999V and VC-RL99V have no page. The general body still counts both.
    u999_html = f"""<html><head><title>ZX9 only</title></head><body>
<p>Model ZX9 upright vacuum cleaner</p>
<p>Weight 4 kg</p>
{fillers}
<p>Also see VC-U999V</p>
</body></html>""".encode()
    rl99_html = f"""<html><head><title>ZX9 only</title></head><body>
<p>Model ZX9 upright vacuum cleaner</p>
<p>Weight 4 kg</p>
{fillers}
<p>Also see VC-RL99V</p>
</body></html>""".encode()

    def only_line(data, fragment):
        hits = [ln for ln in extract_lines(data) if fragment in ln]
        if len(hits) != 1:
            raise SystemExit(f"selftest fixture line {fragment!r} matched {hits!r}")
        return hits[0]

    single_model = only_line(single_html, "Model ZX9")
    single_weight = only_line(single_html, "Weight 4 kg")
    header_model = only_line(header_html, "Model ZX9")
    header_weight = only_line(header_html, "Weight 4 kg")
    body_model = only_line(body_html, "Model ZX9")
    body_weight = only_line(body_html, "Weight 4 kg")
    multi_model = only_line(multi_html, "Model ZX9")
    multi_zx8 = only_line(multi_html, "Model ZX8")
    multi_weight = only_line(multi_html, "Weight 4 kg")
    head_model = only_line(headspec_html, "Model ZX9")
    head_weight = only_line(headspec_html, "Weight 4 kg")
    orphan_model = only_line(orphan_html, "Model ZX9")
    orphan_weight = only_line(orphan_html, "Weight 4 kg")
    vc_model = only_line(vc_html, "Model VC13M2510W")
    hyphen_model = only_line(hyphen_html, "Model ZX9")
    hyphen_weight = only_line(hyphen_html, "Weight 4 kg")
    letter_model = only_line(letter_html, "Model ZX9")
    letter_weight = only_line(letter_html, "Weight 4 kg")
    u999_model = only_line(u999_html, "Model ZX9")
    u999_weight = only_line(u999_html, "Weight 4 kg")
    rl99_model = only_line(rl99_html, "Model ZX9")
    rl99_weight = only_line(rl99_html, "Weight 4 kg")
    form40 = " ".join(["upright"] + ["filler"] * 39)
    form41 = " ".join(["upright"] + ["filler"] * 40)
    if len(form40.split()) != 40 or len(form41.split()) != 41:
        raise SystemExit("selftest form-line word counts drifted")
    def pair_html(form_line, extra=""):
        return (
            "<html><head><title>ZX9 only</title></head><body>\n"
            "<p>Model ZX9</p>\n"
            f"<p>{form_line}</p>\n"
            f"{extra}"
            "</body></html>"
        ).encode()
    pair_html_ok = pair_html("This machine is an upright vacuum.")
    pair_html_40 = pair_html(form40)
    pair_html_other = pair_html("This upright vacuum replaces ZX8.")
    pair_html_guard = pair_html("This machine is an upright vacuum.", "<p>Also see ZX8</p>\n")
    pair_html_long = pair_html(form41)
    pair_html_head = b"""<html><head><title>ZX9 only</title></head><body>
<h1>Upright vacuum</h1>
<p>Model ZX9</p>
</body></html>"""
    html_sha, pdf_sha = _sha(html), _sha(pdf)
    single_sha, header_sha = _sha(single_html), _sha(header_html)
    body_sha, multi_sha, headspec_sha = _sha(body_html), _sha(multi_html), _sha(headspec_html)
    orphan_sha = _sha(orphan_html)
    vc_sha, hyphen_sha, letter_sha = _sha(vc_html), _sha(hyphen_html), _sha(letter_html)
    u999_sha, rl99_sha = _sha(u999_html), _sha(rl99_html)
    pair_sha = _sha(pair_html_ok)
    pair40_sha = _sha(pair_html_40)
    pair_other_sha = _sha(pair_html_other)
    pair_guard_sha = _sha(pair_html_guard)
    pair_long_sha = _sha(pair_html_long)
    pair_head_sha = _sha(pair_html_head)
    old_bytes = b"<html><body><p>old</p></body></html>"
    old_sha = _sha(old_bytes)

    tmp = tempfile.mkdtemp(prefix="vw-verify-selftest-")
    env = dict(os.environ)
    env.update(GIT_AUTHOR_NAME="verify", GIT_AUTHOR_EMAIL="verify@example.com",
               GIT_COMMITTER_NAME="verify", GIT_COMMITTER_EMAIL="verify@example.com")
    evidence = os.path.join(tmp, "evidence")
    for sha, data in ((html_sha, html), (pdf_sha, pdf), (old_sha, old_bytes),
                       (single_sha, single_html), (header_sha, header_html),
                       (body_sha, body_html), (multi_sha, multi_html), (headspec_sha, headspec_html),
                       (orphan_sha, orphan_html), (vc_sha, vc_html),
                       (hyphen_sha, hyphen_html), (letter_sha, letter_html),
                       (u999_sha, u999_html), (rl99_sha, rl99_html),
                       (pair_sha, pair_html_ok), (pair40_sha, pair_html_40),
                       (pair_other_sha, pair_html_other), (pair_guard_sha, pair_html_guard),
                       (pair_long_sha, pair_html_long), (pair_head_sha, pair_html_head)):
        path = os.path.join(evidence, "by-sha256", sha)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    _git(repo, env, "init", "-b", "main")
    src = {
        "acme-zx9-html": {"url": "https://example.test/zx9", "title": "ZX9 page", "publisher": "Acme",
                          "source_type": "oem_web", "retrieved": "2026-11-21", "sha256": html_sha,
                          "pages": 1, "text_extractable": True, "covers_models": []},
        "acme-old-src": {"url": "https://example.test/old", "title": "old", "publisher": "Acme",
                         "source_type": "oem_web", "retrieved": "2026-11-21", "sha256": old_sha,
                         "pages": 1, "text_extractable": True, "covers_models": []},
        # Listed on a page and never quoted. No evidence file. Carried from main, so it must pass.
        "acme-prov": {"url": "https://example.test/prov", "title": "prov", "publisher": "Acme",
                      "source_type": "manual_library", "retrieved": "2026-11-21", "sha256": "1" * 64,
                      "pages": 1, "text_extractable": True, "covers_models": []},
    }
    _write_yaml(os.path.join(repo, "data", "sources", "acme.yaml"), src)
    good = _model("acme-good", ok, "acme-zx9-html", type_basis=_claim("upright", "acme-zx9-html", ok),
                  specs={"motor_power_w": _claim("400", "acme-zx9-html", power)})
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-good.yaml"), good)
    unk = _model("acme-unk", ok, "acme-zx9-html", type="unknown",
                 sources=["acme-zx9-html", "acme-prov"])
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-unk.yaml"), unk)
    # Case 2 base: this page lists acme-prov and does not quote it.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-quoted.yaml"),
                _model("acme-quoted", ok, "acme-zx9-html",
                       sources=["acme-zx9-html", "acme-prov"]))
    # Case 3 base: this page does not list acme-prov. acme-unk does.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-cross.yaml"),
                _model("acme-cross", ok, "acme-zx9-html"))
    old = _model("acme-old", "not a full line", "acme-old-src")
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-old.yaml"), old)
    kept = _model("acme-e", ok, "acme-zx9-html", subtype="commercial", family="acme-fam",
                  type_basis=_claim("upright", "acme-zx9-html", ok))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-e.yaml"), kept)
    fam = {"kind": "family", "id": "acme-fam", "brand": "acme", "name": "Acme", "type": "upright",
           "models": ["acme-e"], "sources": ["acme-zx9-html"], "status": "stub",
           "covered_model_numbers": [_claim("ZX9", "acme-zx9-html", ok)]}
    _write_yaml(os.path.join(repo, "data", "families", "acme", "acme-fam.yaml"), fam)
    _git(repo, env, "add", "-A")
    _git(repo, env, "commit", "-m", "base")
    _git(repo, env, "checkout", "-b", "pr")

    # No changed pages or new sources: neither full-tree index has a consumer.
    from unittest.mock import patch
    with patch.object(sys.modules[__name__], "load_brand_catalog") as catalog, \
            patch.object(sys.modules[__name__], "cited_in_tree") as cited:
        if collect(repo, "main") != ([], []):
            raise SystemExit("unchanged checkout failed quote verification")
        catalog.assert_not_called()
        cited.assert_not_called()

    # Registry violations must still fail even with no model or family diff.
    source_path = os.path.join(repo, "data", "sources", "acme.yaml")
    edited = dict(src)
    del edited["acme-prov"]
    edited["acme-old-src"] = dict(src["acme-old-src"], title="edited")
    edited["acme-duplicate"] = dict(src["acme-old-src"])
    _write_yaml(source_path, edited)
    violations, _ = collect(repo, "main")
    _write_yaml(source_path, src)
    for key, reason in (("acme-prov", "(dropped)"), ("acme-old-src", "(changed)"),
                        ("acme-duplicate", "cited by no page"), ("acme-duplicate", "already registered")):
        if not any(field == key and reason in why for _, field, why in violations):
            raise SystemExit(f"missing source-only failure for {key}: {reason}")

    # (a) not a full line
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-a.yaml"),
                _model("acme-a", ok[1:], "acme-zx9-html"))
    # (b) bytes missing
    missing = {"url": "https://example.test/missing", "title": "missing", "publisher": "Acme",
               "source_type": "oem_web", "retrieved": "2026-11-21",
               "sha256": "0" * 64, "pages": 1, "text_extractable": True, "covers_models": []}
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-b.yaml"),
                _model("acme-b", ok, "acme-missing", sources=["acme-missing"],
                       model_number=_claim("ZX9", "acme-missing", ok)))
    # (c) heading h1 (line is valid and even names the type), title, og:title, h2, missing code, missing form word
    def typed(ident, basis):
        return _model(ident, ok, "acme-zx9-html", type_basis=_claim("upright", "acme-zx9-html", basis))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-c-h1.yaml"), typed("acme-c-h1", h1))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-c-title.yaml"), typed("acme-c-title", "ZX9 Upright"))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-c-og.yaml"), typed("acme-c-og", "OG ZX9 Upright Vacuum"))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-c-h2.yaml"), typed("acme-c-h2", h2))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-c-h4.yaml"), typed("acme-c-h4", h4))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-c-code.yaml"), typed("acme-c-code", no_code))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-c-form.yaml"), typed("acme-c-form", no_form))
    # (d) spec line has no model code
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-d.yaml"),
                _model("acme-d", ok, "acme-zx9-html", type_basis=_claim("upright", "acme-zx9-html", ok),
                       specs={"motor_power_w": _claim("400", "acme-zx9-html", power_nocode)}))
    # 501 must not match inside 5010. Identity and type_basis use the bounded 501 line.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-501.yaml"),
                _model("acme-501", line_501, "acme-zx9-html",
                       model_number=_claim("501", "acme-zx9-html", line_501),
                       type_basis=_claim("upright", "acme-zx9-html", line_501),
                       specs={"motor_power_w": _claim("400", "acme-zx9-html", line_5010)}))
    # AR-51 and AR 51 both count as AR51. This page must pass.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-ar.yaml"),
                _model("acme-ar", line_hyphen, "acme-zx9-html",
                       model_number=_claim("AR51", "acme-zx9-html", line_hyphen),
                       type_basis=_claim("upright", "acme-zx9-html", line_space),
                       specs={"motor_power_w": _claim("400", "acme-zx9-html", line_hyphen)}))
    # (g) synthesized label on a real line
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-g.yaml"),
                _model("acme-g", sku_line, "acme-zx9-html"))
    # Case 1: main listed acme-prov here, and this branch still does not quote it.
    # Replacing the Tier C placeholder `unknown` with a real type is allowed.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-unk.yaml"),
                _model("acme-unk", ok, "acme-zx9-html", type="upright",
                       sources=["acme-zx9-html", "acme-prov"],
                       type_basis=_claim("upright", "acme-zx9-html", ok)))
    # Case 2: the same main-listed key is quoted, and its bytes are absent.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-quoted.yaml"),
                _model("acme-quoted", ok, "acme-prov",
                       sources=["acme-zx9-html", "acme-prov"]))
    # Case 3: acme-prov is on main only because another page lists it.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-cross.yaml"),
                _model("acme-cross", ok, "acme-zx9-html",
                       sources=["acme-zx9-html", "acme-prov"]))
    # No blob at the merge-base for this path, so acme-prov is not exempt here.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-noblob.yaml"),
                _model("acme-noblob", ok, "acme-zx9-html",
                       sources=["acme-zx9-html", "acme-prov"]))
    # Case 4: a sources-list key this pull request adds, with no bytes and no quote, still fails.
    src["acme-nobits"] = {"url": "https://example.test/nobits", "title": "nobits", "publisher": "Acme",
                          "source_type": "oem_web", "retrieved": "2026-11-21", "sha256": "2" * 64,
                          "pages": 1, "text_extractable": True, "covers_models": []}
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-listonly.yaml"),
                _model("acme-listonly", ok, "acme-zx9-html",
                       sources=["acme-zx9-html", "acme-nobits"],
                       type_basis=_claim("upright", "acme-zx9-html", ok)))
    # (e) lose type and subtype; drop type_basis so (c) is not also the failure under test
    lost = _model("acme-e", ok, "acme-zx9-html", type="stick", family="acme-fam")
    lost.pop("subtype", None)
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-e.yaml"), lost)
    fam_bad = dict(fam)
    fam_bad["specs"] = {"weight_kg": _claim("1", "acme-zx9-html", h2)}
    _write_yaml(os.path.join(repo, "data", "families", "acme", "acme-fam.yaml"), fam_bad)
    # PDF page whose quote is one full pdftotext line: must pass
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-pdf.yaml"),
                _model("acme-pdf", pdf_line, "acme-pdf", sources=["acme-pdf"],
                       model_number=_claim("ZX9", "acme-pdf", pdf_line),
                       type_basis=_claim("upright", "acme-pdf", pdf_line)))
    # (f) change an existing entry, drop one, append an uncited key and a duplicate sha
    src["acme-zx9-html"] = dict(src["acme-zx9-html"], title="changed title")
    src.pop("acme-old-src")
    src["acme-missing"] = missing
    src["acme-unused"] = dict(missing, sha256=pdf_sha, url="https://example.test/unused", title="unused")
    src["acme-dupsha"] = dict(missing, sha256=html_sha, url="https://example.test/dup", title="dup")
    src["acme-pdf"] = {"url": "https://example.test/pdf", "title": "pdf", "publisher": "Acme",
                       "source_type": "oem_manual", "retrieved": "2026-11-21", "sha256": pdf_sha,
                       "pages": 1, "text_extractable": True, "covers_models": []}
    def _src(key, sha, title):
        src[key] = {"url": f"https://example.test/{key}", "title": title, "publisher": "Acme",
                    "source_type": "oem_spec_sheet", "retrieved": "2026-11-21", "sha256": sha,
                    "pages": 1, "text_extractable": True, "covers_models": []}
    _src("acme-single-html", single_sha, "ZX9 only")
    _src("acme-header-html", header_sha, "Specifications")
    _src("acme-body-html", body_sha, "ZX9 only")
    _src("acme-multi-html", multi_sha, "ZX9 and ZX8 sheet")
    _src("acme-headspec-html", headspec_sha, "ZX9 only")
    _src("acme-orphan-html", orphan_sha, "ZX9 only")
    _src("acme-vc-html", vc_sha, "VC13M2510W")
    _src("acme-hyphen-html", hyphen_sha, "ZX9 only")
    _src("acme-letter-html", letter_sha, "ZX9 only")
    _src("acme-u999-html", u999_sha, "ZX9 only")
    _src("acme-rl99-html", rl99_sha, "ZX9 only")
    _src("acme-pair-html", pair_sha, "ZX9 only")
    _src("acme-pair40-html", pair40_sha, "ZX9 only")
    _src("acme-pair-other-html", pair_other_sha, "ZX9 only")
    _src("acme-pair-guard-html", pair_guard_sha, "ZX9 only")
    _src("acme-pair-long-html", pair_long_sha, "ZX9 only")
    _src("acme-pair-head-html", pair_head_sha, "ZX9 only")
    def _pair_page(ident, data, src_key, form_fragment):
        extracted = extract_lines(data)
        code_at = [i for i, ln in enumerate(extracted) if ln == "Model ZX9"]
        form_at = [i for i, ln in enumerate(extracted) if form_fragment in ln]
        if len(code_at) != 1 or len(form_at) != 1 or code_at[0] == form_at[0]:
            raise SystemExit(f"selftest pair lines for {ident} code={code_at} form={form_at} lines={extracted!r}")
        basis = _claim("upright", src_key, extracted[code_at[0]])
        basis["loc"] = f"lines {code_at[0] + 1} and {form_at[0] + 1}"
        return _model(ident, extracted[code_at[0]], src_key, type_basis=basis)
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-pair.yaml"),
                _pair_page("acme-pair", pair_html_ok, "acme-pair-html", "This machine is an upright vacuum."))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-pair40.yaml"),
                _pair_page("acme-pair40", pair_html_40, "acme-pair40-html", form40))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-pair-other.yaml"),
                _pair_page("acme-pair-other", pair_html_other, "acme-pair-other-html", "replaces ZX8"))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-pair-guard.yaml"),
                _pair_page("acme-pair-guard", pair_html_guard, "acme-pair-guard-html", "This machine is an upright vacuum."))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-pair-long.yaml"),
                _pair_page("acme-pair-long", pair_html_long, "acme-pair-long-html", form41))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-pair-head.yaml"),
                _pair_page("acme-pair-head", pair_html_head, "acme-pair-head-html", "Upright vacuum"))
    # Single-model sheet: the spec line has no model code and still passes.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-single.yaml"),
                _model("acme-single", single_model, "acme-single-html",
                       type_basis=_claim("upright", "acme-single-html", single_model),
                       specs={"weight_kg": _claim("4", "acme-single-html", single_weight)}))
    # Title does not name the model; the first header line does. The spec line still passes.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-header.yaml"),
                _model("acme-header", header_model, "acme-header-html",
                       type_basis=_claim("upright", "acme-header-html", header_model),
                       specs={"weight_kg": _claim("4", "acme-header-html", header_weight)}))
    # Title and header name only ZX9, but ZX8 appears later in the document. Must fail.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-body.yaml"),
                _model("acme-body", body_model, "acme-body-html",
                       type_basis=_claim("upright", "acme-body-html", body_model),
                       specs={"weight_kg": _claim("4", "acme-body-html", body_weight)}))
    # Multi-model sheet: the title names ZX9 and ZX8. The spec line must fail.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-multi.yaml"),
                _model("acme-multi", multi_model, "acme-multi-html",
                       type_basis=_claim("upright", "acme-multi-html", multi_model),
                       specs={"weight_kg": _claim("4", "acme-multi-html", multi_weight)}))
    # The other model on that sheet, so ZX8 is a brand model code. This page quotes its own line.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-zx8.yaml"),
                _model("acme-zx8", multi_zx8, "acme-multi-html",
                       model_number=_claim("ZX8", "acme-multi-html", multi_zx8),
                       type_basis=_claim("upright", "acme-multi-html", multi_zx8)))
    # ZX7 has no page. It still counts, because it matches the brand's ZX-plus-digits pattern.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-orphan.yaml"),
                _model("acme-orphan", orphan_model, "acme-orphan-html",
                       type_basis=_claim("upright", "acme-orphan-html", orphan_model),
                       specs={"weight_kg": _claim("4", "acme-orphan-html", orphan_weight)}))
    # Registered SKU so the VC prefix is learned. This page quotes its own code and must pass.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-vc.yaml"),
                _model("acme-vc", vc_model, "acme-vc-html",
                       model_number=_claim("VC13M2510W", "acme-vc-html", vc_model),
                       type_basis=_claim("upright", "acme-vc-html", vc_model)))
    # VC-7999V has no page. Hyphen plus a trailing letter still counts as another model.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-vc7999.yaml"),
                _model("acme-vc7999", hyphen_model, "acme-hyphen-html",
                       type_basis=_claim("upright", "acme-hyphen-html", hyphen_model),
                       specs={"weight_kg": _claim("4", "acme-hyphen-html", hyphen_weight)}))
    # VC-H99 has no page. A letter then digits after the prefix still counts.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-vch99.yaml"),
                _model("acme-vch99", letter_model, "acme-letter-html",
                       type_basis=_claim("upright", "acme-letter-html", letter_model),
                       specs={"weight_kg": _claim("4", "acme-letter-html", letter_weight)}))
    # VC-U999V and VC-RL99V have no page. The general body counts both.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-vcu999.yaml"),
                _model("acme-vcu999", u999_model, "acme-u999-html",
                       type_basis=_claim("upright", "acme-u999-html", u999_model),
                       specs={"weight_kg": _claim("4", "acme-u999-html", u999_weight)}))
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-vcrl99.yaml"),
                _model("acme-vcrl99", rl99_model, "acme-rl99-html",
                       type_basis=_claim("upright", "acme-rl99-html", rl99_model),
                       specs={"weight_kg": _claim("4", "acme-rl99-html", rl99_weight)}))
    # Single-model document, but the spec line is a heading. Must fail.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-headspec.yaml"),
                _model("acme-headspec", head_model, "acme-headspec-html",
                       type_basis=_claim("upright", "acme-headspec-html", head_model),
                       specs={"weight_kg": _claim("4", "acme-headspec-html", head_weight)}))
    _write_yaml(os.path.join(repo, "data", "sources", "acme.yaml"), src)
    _git(repo, env, "add", "-A")
    _git(repo, env, "commit", "-m", "bad")

    saved_evidence = os.environ.get("EVIDENCE_DIR")
    os.environ["EVIDENCE_DIR"] = evidence
    saved = os.getcwd()
    # An uncommitted worktree page listing the keys, and git/env redirects at a decoy
    # checkout, must not grant the exemption.
    _write_yaml(os.path.join(repo, "data", "models", "acme", "acme-worktree.yaml"),
                _model("acme-worktree", ok, "acme-zx9-html",
                       sources=["acme-zx9-html", "acme-prov", "acme-nobits"]))
    decoy = os.path.join(tmp, "decoy")
    os.makedirs(decoy)
    _git(decoy, env, "init", "-b", "main")
    _git(decoy, env, "commit", "--allow-empty", "-m", "decoy")
    poison = {
        "GIT_DIR": os.path.join(decoy, ".git"),
        "GIT_WORK_TREE": decoy,
        "GIT_INDEX_FILE": os.path.join(tmp, "not-an-index"),
        "GIT_OBJECT_DIRECTORY": os.path.join(tmp, "not-objects"),
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": os.path.join(tmp, "not-alt"),
        "VERIFY_QUOTES_EXEMPT_SOURCES": "acme-prov,acme-nobits",
    }
    saved_env = {key: os.environ.get(key) for key in poison}
    os.environ.update(poison)
    worktree_page = os.path.join(repo, "data", "models", "acme", "acme-worktree.yaml")
    os.chdir(repo)
    try:
        fails, _pages = collect(repo, merge_base(repo))
    finally:
        os.chdir(saved)
        for key, old in saved_env.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
        if os.path.isfile(worktree_page):
            os.remove(worktree_page)
    text = "\n".join(f"{p}\t{field}\t{reason}" for p, field, reason in fails)
    expect = [
        ("acme-a", "quote is not a full line"),
        ("acme-b", "bytes for source acme-missing not found"),
        ("acme-quoted", "bytes for source acme-prov not found"),
        ("acme-cross", "bytes for source acme-prov not found"),
        ("acme-noblob", "bytes for source acme-prov not found"),
        ("acme-listonly", "bytes for source acme-nobits not found"),
        ("acme-c-h1", "type_basis line is a heading (h1)"),
        ("acme-c-title", "type_basis line is a heading (title)"),
        ("acme-c-og", "type_basis line is a heading (og:title)"),
        ("acme-c-h2", "type_basis line is a heading (h2)"),
        ("acme-c-h4", "type_basis line is a heading (h4)"),
        ("acme-501", "spec quote does not contain the model code"),
        ("acme-c-code", "does not contain the model code and a form word"),
        ("acme-c-form", "does not contain the model code and a form word"),
        ("acme-d", "spec quote does not contain the model code"),
        ("acme-body", "spec quote does not contain the model code"),
        ("acme-multi", "spec quote does not contain the model code"),
        ("acme-headspec", "spec quote does not contain the model code"),
        ("acme-orphan", "spec quote does not contain the model code"),
        ("acme-vc7999", "spec quote does not contain the model code"),
        ("acme-vch99", "spec quote does not contain the model code"),
        ("acme-vcu999", "spec quote does not contain the model code"),
        ("acme-vcrl99", "spec quote does not contain the model code"),
        ("acme-g", "synthesized label"),
        ("acme-e", "lost type upright"),
        ("acme-e", "lost subtype commercial"),
        ("acme-fam", "spec quote does not contain the model code"),
        ("sources", "appended source is cited by no page"),
        ("sources", "already registered under"),
        ("acme-zx9-html", "changed"),
        ("acme-old-src", "dropped"),
        ("acme-pair-other", "type_basis form line names another model"),
        ("acme-pair-guard", "type_basis document is not a single-model sheet"),
        ("acme-pair-long", "type_basis form line is 41 words"),
        ("acme-pair-head", "type_basis form line is a heading"),
    ]
    missing_expect = [pair for pair in expect if not any(pair[0] in line and pair[1] in line for line in text.splitlines())]
    bad_good = [line for line in text.splitlines() if line.startswith((
        "acme-good\t", "acme-pdf\t", "acme-old\t", "acme-ar\t", "acme-unk\t",
        "acme-single\t", "acme-header\t", "acme-zx8\t", "acme-vc\t",
        "acme-pair\t", "acme-pair40\t"))]
    if missing_expect or bad_good:
        print(text)
        print("SELFTEST MISSING", missing_expect)
        print("SELFTEST UNEXPECTED", bad_good)
        return 1
    def _page_fail(pid):
        return [line for line in text.splitlines() if line.startswith(pid + "\t")]
    other_fail = _page_fail("acme-pair-other")
    guard_fail = _page_fail("acme-pair-guard")
    if any("single-model sheet" in line for line in other_fail):
        print("SELFTEST form-line other model was reported as a guard failure", other_fail)
        return 1
    if any("form line names another model" in line for line in guard_fail):
        print("SELFTEST guard failure was reported as a form-line other model", guard_fail)
        return 1
    # uncited keys are acme-unused and acme-dupsha (dupsha is also a sha collision)
    if "acme-unused" not in text or "acme-dupsha" not in text:
        print(text)
        print("SELFTEST MISSING uncited appended keys")
        return 1
    os.chdir(repo)
    try:
        drop_failing(repo, merge_base(repo), fails, collect(repo, merge_base(repo))[1])
        after, _p = collect(repo, merge_base(repo))
    finally:
        os.chdir(saved)
    after_text = "\n".join(f"{p}\t{f}\t{r}" for p, f, r in after)
    if os.path.isfile(os.path.join(repo, "data", "models", "acme", "acme-a.yaml")):
        print("SELFTEST drop-failing left a new failing page")
        return 1
    restored = yaml.safe_load(open(os.path.join(repo, "data", "models", "acme", "acme-e.yaml"), encoding="utf-8"))
    if restored.get("type") != "upright" or restored.get("subtype") != "commercial":
        print("SELFTEST drop-failing did not restore the page", restored.get("type"), restored.get("subtype"))
        return 1
    fam_now = yaml.safe_load(open(os.path.join(repo, "data", "families", "acme", "acme-fam.yaml"), encoding="utf-8"))
    if fam_now.get("specs"):
        print("SELFTEST drop-failing did not restore the family file")
        return 1
    reg_now = sources.load_sources(repo, include_auto=True)
    if "acme-unused" in reg_now or "acme-dupsha" in reg_now or "acme-missing" in reg_now:
        print("SELFTEST drop-failing left an uncited appended key", sorted(reg_now))
        return 1
    if "acme-pdf" not in reg_now:
        print("SELFTEST drop-failing removed a cited appended key")
        return 1
    # Edited and deleted historical keys are still failures: drop-failing only restores pages and uncited appends.
    if not any("changed" in r and f == "acme-zx9-html" for _p, f, r in after):
        print(after_text)
        print("SELFTEST expected the changed historical source to remain")
        return 1
    if not any("dropped" in r and f == "acme-old-src" for _p, f, r in after):
        print(after_text)
        print("SELFTEST expected the dropped historical source to remain")
        return 1
    orphan = os.path.join(tmp, "orphan")
    os.makedirs(orphan)
    _git(orphan, env, "init", "-b", "side")
    _git(orphan, env, "commit", "--allow-empty", "-m", "no-main")
    try:
        merge_base(orphan)
    except SystemExit as exc:
        if exc.code in (0, None):
            print("SELFTEST merge-base exited without an error", exc.code)
            return 1
    else:
        print("SELFTEST merge-base resolved with no main")
        return 1
    shutil.rmtree(tmp, ignore_errors=True)
    if saved_evidence is None:
        os.environ.pop("EVIDENCE_DIR", None)
    else:
        os.environ["EVIDENCE_DIR"] = saved_evidence
    print(f"verify_quotes selftest: OK ({len(fails)} fixture failures, drop-failing restored pages)")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        return selftest()
    return run(drop="--drop-failing" in argv, strict_dom="--strict-dom" in argv)


if __name__ == "__main__":
    sys.exit(main())
