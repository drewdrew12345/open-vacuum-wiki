#!/usr/bin/env python3
"""Does the manual behind a part, care step or known issue cover this page's exact model?

verify_quotes.py proves that a manual prints a line. This asks whether that manual is for this machine.
A manual counts in one of three ways:

  printed   one of its lines prints the page's model code, a covered number or an alias
  linked    it prints the code without the store's suffix ("4275 SERIES" for 4275F, "DCV517" for DCV517B), and the
            maker's own page for the exact model, which the wiki page cites, links to that very file
  checked   tools/manual-covers-checked.yaml names the page and the document, because the model appears only in a picture

A suffix is one or two letters, a letter and a digit, or a hyphen or dot and one character (RSQ1.6). A last digit counts only when the
manual says "series" on that line (3515 SERIES for 35151). A longer or a different code never counts: BISSELL's page
for 3418 links to a guide for 34152.
"""
import functools
import html
import os
import re
from urllib.parse import unquote

import yaml

CHECKED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual-covers-checked.yaml")
DOCUMENTS = {"oem_manual", "oem_pdf", "oem_spec_sheet", "oem_parts_list"}
PAGES = {"oem_web", "mfr_product_page_auto"}
FIELD = re.compile(r"(?:consumables|parts|maintenance|issues)\b")
_LINK = re.compile(r"""(?:https?:)?//[^\s"'<>\\]+?\.pdf(?![a-z0-9])""", re.I)
_SUFFIX = re.compile(r"(?i)[-.][a-z0-9]|[a-z]{1,2}|[a-z]\d|\d")


def file_url(url):
    """Address without scheme, query and Wayback prefix, so that two captures of one file compare equal."""
    url = unquote(html.unescape(str(url or "")))
    url = re.sub(r"^https?://web\.archive\.org/web/\d+[a-z_]*/", "", url)
    return re.sub(r"^(?:https?:)?//", "", url).split("?")[0].split("#")[0].casefold()


def linked_files(data):
    """Every PDF address in a saved web page, also those inside its scripts."""
    text = html.unescape(data.decode("utf-8", "replace")).replace("\\u002F", "/").replace("\\u002f", "/").replace("\\/", "/")
    return {file_url(link) for link in _LINK.findall(text)}


def without_suffix(code):
    """[(code without its suffix, needs "series" on the line)], shortest suffix first."""
    code, out = str(code).strip(), []
    for size in (1, 2):
        base, tail = code[:-size], code[-size:]
        if _SUFFIX.fullmatch(tail) and base[-1:].isalnum() and re.search(r"\d", base) and len(re.sub(r"[^A-Za-z0-9]", "", base)) >= 4:
            out.append((base, tail.isdigit()))
    return out


@functools.lru_cache(maxsize=1)
def _checked():
    if not os.path.exists(CHECKED):
        return frozenset()
    with open(CHECKED, encoding="utf-8") as stream:
        rows = (yaml.safe_load(stream) or {}).get("checked") or []
    return frozenset((row["id"], row["source"]) for row in rows if row.get("why"))


_MODEL_ROW = re.compile(r"\s*Model {5,}(\S+)(?:\s{5,}\S.*)?\s*")


def linked_model_row(doc, sid, reg, lines_for, alias, quote):
    """True when the cited line is the manual's first "Model" row, it holds this alias, and the manual is this machine's.

    ECOVACS draws the name on the cover as a picture, so the manual prints only its own code ("Model   DEX61-P"). It is this
    machine's manual when a cited maker page titled exactly this model links to that file and to no other PDF.
    """
    import verify_quotes as quotes
    got, code = lines_for(sid), (doc.get("model_number") or {}).get("v")
    if not got or got[0][:4] != b"%PDF" or not code or (reg.get(sid) or {}).get("source_type") not in DOCUMENTS:
        return False
    first = next((line for line in got[1] if _MODEL_ROW.fullmatch(line)), None)
    if first is None or quote != first or _MODEL_ROW.fullmatch(first)[1] != alias:
        return False
    for key in doc.get("sources") or []:
        page = lines_for(key) if isinstance(key, str) and (reg.get(key) or {}).get("source_type") in PAGES else None
        if page and page[0][:4] != b"%PDF" and linked_files(page[0]) == {file_url(reg[sid].get("url"))} and any(
                quotes.names_exactly(title, code, doc.get("brand")) for title in quotes.maker_titles(page[0])):
            return True
    return False


def problem(doc, sid, reg, lines_for, codes, checked=None):
    """Why this document does not count for the page, or None. `lines_for(source)` gives (bytes, lines) or None."""
    import verify_quotes as quotes
    got = lines_for(sid)
    if got is None or (reg.get(sid) or {}).get("source_type") not in DOCUMENTS:
        return None  # missing bytes are reported by the quote check
    lines = got[1]
    if any(quotes.contains_code(line, code) for code in codes for line in lines):
        return None
    if (doc.get("id"), sid) in (_checked() if checked is None else checked):
        return None
    series = any(quotes.contains_code(line, base) and (not needs_word or re.search(r"(?i)\bseries\b", line))
                 for code in codes for base, needs_word in without_suffix(code) for line in lines)
    if not series:
        return f"document {sid} never prints this page's model"
    target = file_url((reg.get(sid) or {}).get("url"))
    for key in doc.get("sources") or []:
        if not isinstance(key, str) or (reg.get(key) or {}).get("source_type") not in PAGES:
            continue
        page = lines_for(key)
        if page and page[0][:4] != b"%PDF" and target in linked_files(page[0]) and any(
                quotes.contains_code(line, code) for code in codes for line in page[1]):
            return None
    return f"document {sid} prints only the series, and no cited maker page for this exact model links to it"
