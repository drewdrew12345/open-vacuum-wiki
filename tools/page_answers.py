#!/usr/bin/env python3
"""Care advice and selected Shark specs from the questions and answers on the maker's own page for one model.

Makers often print the filter schedule only there, folded away until a reader clicks the question:

  How often should I wash the filters?                                       the question
  Pre-motor foam filters: rinse and air-dry (for 24 hours) every 3 months.   an answer line

A care step (`maintenance`) may cite an answer line with the loc `line N, answer to line M`. Only the exact
Shark spec answers in shark_answers may also use it. Hidden text still cannot support identity, type, parts or supplies.

It holds only when
- the page belongs to this model: its title prints the exact model number, or its address ends in the number and the
  page prints that number in plain sight. No title may name another model;
- line M is a question, line N follows within 12 lines, and every line from M+1 to N is part of the answer;
- neither the question nor the answer names another model, and neither is a review, a comparison or a related product;
- the questions and answers are about this product. Makers copy them from page to page: BISSELL's page for the CleanView
  HydroSteam answers questions about the CleanView Max Allergen. When they name another product of the brand that has a
  page here, and never name this one, none of them counts;
- the quote is the whole answer line, or whole sentences of it, word for word. Some answers run past the quote limit.

  EVIDENCE_DIR=... python3 tools/page_answers.py MODEL_ID...   # print the answers the saved pages offer
"""
import functools
import glob
import os
import re
import sys
from urllib.parse import unquote, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SOURCES = {"oem_web", "mfr_product_page_auto"}
FIELD = re.compile(r"maintenance\[\d+\]\.refs\[\d+\]\Z")
REACH = 12
_LOC = re.compile(r"line (\d+), answer to line (\d+)\Z")
_QUESTION_TAGS = {"faq", "hidden", "h2", "h3", "h4", "h5", "h6"}
_ANSWER_TAGS = {"faq", "hidden"}
# The feedback form under each answer.
_CHROME = re.compile(r"(?i)(?:was this (?:information|answer|article) helpful\?|yes|no|comments?:?|submit|send|thank you for your feedback|"
                     r"your feedback is on its way to us|something went wrong, please try again later)\.?")
# Where a product's own name ends and the plain description starts: "CleanView Max Allergen | Upright Vacuum".
_PLAIN = set("vacuum vacuums vac cleaner robot cordless corded upright stick handheld hand canister wet lightweight bagless bagged carpet "
             "sweeper steam with for floor hard spot portable self-emptying mop and series kit w/".split())
_CARE = re.compile(r"(?i)\b(?:clean|wash|rins|replac|chang|empt|filter|bag|brush|roller|pad|belt|descal|maint)")


def answer_loc(loc):
    m = _LOC.fullmatch(str(loc or ""))
    return tuple(map(int, m.groups())) if m else None


def quoted(line, quote):
    """True when the quote is the line, or one or more whole sentences in a row from it."""
    if quote == line:
        return True
    if not isinstance(quote, str) or len(quote.split()) < 4 or not re.search(r"[.!?]\Z", quote):
        return False
    return any(re.fullmatch(r"(?:.*[.!?])?\s*", line[:m.start()], re.S) and re.match(r"\s|\Z", line[m.end():])
               for m in re.finditer(re.escape(quote), line))


def _words(text):
    return re.findall(r"[^\W_][\w+-]*", re.sub(r"[™®©]", "", str(text or "")))


def product_name(name, brand, codes=()):
    """The product's own name, without the brand, the model number and the plain description after it."""
    skip, out = {w.casefold() for code in codes for w in _words(code)} | {w.casefold() for w in _words(brand)}, []
    for word in _words(name):
        if word.casefold() in _PLAIN:
            break
        if word.casefold() not in skip:
            out.append(word)
    return " ".join(out)


@functools.lru_cache(maxsize=None)
def brand_products(brand):
    """The product names of two words or more on this brand's pages."""
    root, out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "models"), set()
    for path in glob.glob(os.path.join(root, glob.escape(str(brand)), "*.yaml")):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        name, code = (re.search(p, text, re.M) for p in (r"^name: (.*(?:\n  .*)*)", r"^model_number:\n(?:  .*\n)*?  v: (.*)"))
        found = product_name(name[1].strip("'\""), brand, [code[1].strip("'\"")] if code else []) if name else ""
        if len(found.split()) > 1 and re.search(r"[A-Z]", found):
            out.add(found)
    return frozenset(out)


def other_product(lines, rows, titles, doc, own, products):
    """The other product these questions and answers are about, or None."""
    text = " ".join(" ".join(_words(line)) for line, (_text, flags) in zip(lines, rows) if "faq" in flags)
    mine = {w.casefold() for t in [doc.get("name"), *titles, *own] for w in _words(t)}
    for name in sorted(products):
        words = {w.casefold() for w in name.split()}
        # Our pages and the maker's spell names differently ("Cleanview"), so any case matches, but it must look like a name:
        # the CLEAN IT is a product, "to clean it" is not.
        if words <= mine or not any(all(re.search(r"[A-Z0-9]", w) for w in found.split())
                                    for found in re.findall(rf"(?i)(?<!\S){re.escape(name)}(?!\S)", text)):
            continue
        ours = [w for w in _words(product_name(doc.get("name"), doc.get("brand"), own)) + list(own) if w.casefold() not in words]
        if not any(re.search(rf"(?i)(?<!\S){re.escape(w.rstrip('+'))}\+?(?!\S)", text) for w in ours):
            return name
    return None


def page_problem(data, lines, rows, url, own, others, patterns, brand):
    """Why this is not the maker's own page for this model, or None."""
    import dom_lint
    import verify_quotes as V
    titles = V.maker_titles(data)
    last = unquote(urlparse(str(url or "")).path).rstrip("/").rsplit("/", 1)[-1]
    last = re.sub(r"(?i)\.html?\Z", "", last).casefold()
    if any(str(code).casefold() == last and V._code_token(code) for code in own) and any(
            V.codes_present(text, own) and not dom_lint.context_violation(flags, True) for text, flags in rows):
        return None
    if not any(V.names_exactly(t, code, brand) for t in titles for code in own):
        return "neither the title nor the address of the page gives this exact model number"
    if any(V._TITLE_PARTS.search(t) for t in titles):
        return "the page title is about a part or accessory"
    if any(V._other_model_in(t, own, others, patterns) for t in titles):
        return "the page title names another model"
    return None


def answer_problem(lines, rows, n, m, own, others, patterns):
    """Why line n is not an answer to the question on line m, or None."""
    import verify_quotes as V
    if not 1 <= m < n <= len(lines) or len(rows) != len(lines):
        return "answer line numbers do not fit the extracted document"
    if n - m > REACH:
        return "the answer line is too far from its question"
    if not re.search(r"\?\s*\Z", lines[m - 1]) or _CHROME.fullmatch(lines[m - 1].strip()) or set(rows[m - 1][1]) - _QUESTION_TAGS:
        return "the question line is not a question on this page"
    for k in range(m + 1, n + 1):
        flags = set(rows[k - 1][1])
        if "faq" not in flags or flags - _ANSWER_TAGS or lines[k - 1].rstrip().endswith("?") or _CHROME.fullmatch(lines[k - 1].strip()):
            return "something other than the answer stands between the question and this line"
    if any(V._other_model_in(lines[k - 1], own, others, patterns) for k in range(m, n + 1)):
        return "the question or its answer names another model"
    return None


def _titles(data):
    import verify_quotes as V
    return V.maker_titles(data)


def problems(field, claim, doc, data, lines, rows, own, others, patterns, source_type, url, products=None):
    """Reasons this answer does not support the claim. Empty when it does."""
    spec = field.startswith("specs.") and "v" in claim
    if doc.get("kind") != "model" or not (FIELD.match(field) or spec):
        return ["an answer on a product page can only support a care step or a listed Shark spec"]
    if source_type not in SOURCES or not data or data[:4] == b"%PDF":
        return ["an answer line needs the maker's own product page"]
    n, m = answer_loc(claim.get("loc"))
    # Specs always require the title checks, even on URLs that end in this code.
    why = page_problem(data, lines, rows, None if spec else url, own, others, patterns, doc.get("brand")) or answer_problem(
        lines, rows, n, m, own, others, patterns)
    if why:
        return [why]
    name = other_product(lines, rows, _titles(data), doc, own, brand_products(doc.get("brand")) if products is None else products)
    if name:
        return [f"the questions and answers on this page are about another product, {name}"]
    if spec:
        import shark_answers
        reason = shark_answers.problem(field, claim, doc, data, lines, n, m)
        return [reason] if reason else []
    return [] if quoted(lines[n - 1], claim.get("quote")) else ["answer line does not match the stored quote"]


def find(data, lines, rows, url, own, others, patterns, doc, products=None):
    """(answer line, question line) for every line that could support a care step."""
    if not data or data[:4] == b"%PDF" or len(rows) != len(lines) or page_problem(data, lines, rows, url, own, others, patterns, doc.get("brand")):
        return []
    if other_product(lines, rows, _titles(data), doc, own, brand_products(doc.get("brand")) if products is None else products):
        return []
    out = []
    for m, text in enumerate(lines, 1):
        if text.rstrip().endswith("?"):
            for n in range(m + 1, min(m + REACH, len(lines)) + 1):
                if answer_problem(lines, rows, n, m, own, others, patterns):
                    break
                if _CARE.search(text) or _CARE.search(lines[n - 1]):
                    out.append((n, m))
    return out


def main():
    import dom_lint
    import sources
    import verify_quotes as V
    os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    registry, catalog = sources.load_sources(include_auto=True), V.load_brand_catalog(".")
    for ident in sys.argv[1:]:
        doc = V.load_doc(glob.glob(f"data/models/*/{ident}.yaml")[0])
        own = V._page_codes(doc) or [c for c in V._codes(doc) if V._code_token(c)]
        patterns = V.brand_code_patterns([code for _pid, code in catalog.get(doc.get("brand"), [])])
        for sid in doc.get("sources") or []:
            entry = registry.get(sid) or {}
            data = V.evidence_bytes(entry["sha256"], {}) if entry.get("sha256") and entry.get("source_type") in SOURCES else None
            if data:
                lines, rows = V.extract_lines(data), dom_lint.index_document(data)[0]
                for n, m in find(data, lines, rows, entry.get("url"), own, V.other_brand_codes(doc, catalog), patterns, doc):
                    print(ident, sid, f"line {n}, answer to line {m}", lines[m - 1].strip(), lines[n - 1].strip(), sep="\t")


if __name__ == "__main__":
    main()
