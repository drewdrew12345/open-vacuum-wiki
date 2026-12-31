"""Pre-flight DOM context and PDF loc line numbers for tools/verify_quotes.py.

HTML lines are the same blocks tools/fetch.py html_to_text emits. Each line is
tagged with the elements that contributed its text. A quote that has at least
one untagged occurrence is accepted unless the citation pinpoints a held copy.
h1 and spec-table tags are clean only when the caller says the document is the
model's own page. h2–h6 are never clean.

PDF loc text `line N` is the 1-based pdftotext -layout line. The neighboring
slot is an off-by-one miss. `lines N and M` is a split type_basis loc and is
not read as `line N`. Non-PDF bytes are not checked.
"""
import re
from html.parser import HTMLParser

_DISPLAY_NONE = re.compile(r"(?i)display\s*:\s*none\b")
_CAROUSEL = re.compile(r"(?i)swiper-wrapper|swiper-slide|embla-carousel|slick-slide")
_FAQ = re.compile(r"(?i)ndev-faq|product-tabs|gf_restabs|(?<![a-z0-9])faq(?![a-z0-9])")
TAB_PANE = re.compile(r"(?i)(?<![a-z0-9])tabs?__pane(?![a-z0-9])")
RELATED_PRODUCTS = re.compile(r"(?i)(?<![a-z0-9])related?[-_]products(?![a-z0-9])")
_BREADCRUMB = re.compile(r"(?i)breadcrumb")
_COMPARE = re.compile(r"(?i)comparehtml|(?<![a-z0-9])compare(?![a-z0-9])")
_REVIEW_WIDGET = re.compile(
    r"(?:jdgm-rev(?:__[\w-]+)?|jdgm-review-widget|jdgm-ssr-reviews(?:__[\w-]+)?|"
    r"judgeme_product_reviews|looxReviews|loox-reviews-default|loox-reviews-feed|loox-review|"
    r"loox-review-body|bazaarvoice-review-display|"
    # VEVOR shows review summaries outside the list of customer comments.
    r"DM_reviews_summary|DM_goodReviews|DM_good-reviews(?:-new)?|DM_gr-reviewList|"
    r"js-panelReviewsList|reviewsItem|js-reviewsContent|review_ai(?:_content)?)", re.I
)
VOID_ELEMENTS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
         "meta", "param", "source", "track", "wbr"}
_LINE_NO = re.compile(r"(?i)(?<![a-z0-9])line\s+(\d+)\b")
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}


def attribute_map(attrs):
    out = {}
    for key, val in attrs:
        name = str(key).lower()
        text = val or ""
        if name == "class" and name in out:
            out[name] = out[name] + " " + text
        else:
            out[name] = text
    return out


def review_container(attrs):
    """Exclude customer text in both the source scout and the quote checker."""
    blob = " ".join(attrs.get(key, "") for key in ("class", "id", "role"))
    return (
        attrs.get("data-bv-show", "").strip().casefold() == "reviews"
        or any(_REVIEW_WIDGET.fullmatch(token) for token in blob.split())
        or bool({"review", "reviewbody"} & set(attrs.get("itemprop", "").casefold().split()))
        or any(re.fullmatch(r"https?://schema\.org/Review/?", t, re.I)
               for t in attrs.get("itemtype", "").split())
    )


def sku_breadcrumb(attrs):
    """Tineco uses these classes on the path and each link in it."""
    return any(token in {"sku-crumb-box", "sku-crumb-item"}
               for token in attrs.get("class", "").casefold().split())


def purchase_bar(tag, attrs):
    """ILIFE's mobile purchase menu repeats the product label beside a store link."""
    return tag == "div" and {"products-drop", "products-top"} <= set(attrs.get("class", "").casefold().split())


def product_choice(tag, attrs):
    """Roborock renders the selected model and other offers in the same control."""
    if tag == "label":
        return "v-track-click:select_product_model" in attrs
    if tag not in ("a", "section", "select"):
        return False
    classes = set(attrs.get("class", "").casefold().split())
    if tag == "a":
        return {"model-link", "form-control"} <= classes
    if tag == "select":
        return "as-product-variant" in classes
    return "store-recommendations" in classes


def search_echo(text):
    """ILIFE and Roborock repeat the visitor's query in their result counts."""
    return re.fullmatch(r'(?:results\s+for|[0-9]+\s+item\(s\)\s+found\s+for)\s+".+"', text, re.I) is not None


def blog_wrapper(attrs):
    return any(token.startswith("blog_blog__") for token in attrs.get("class", "").split())


def mark_blog_recommendations(stack, heading):
    """Hold the rest of a nested ECOVACS recommendations block in both parsers.

    The desktop layout for a single item has no product-card class. Mobile
    repeats the cards with different wrappers. Both follow the same heading.
    """
    if (heading.casefold().split() == ["related", "products"] and len(stack) >= 3
            and stack[-1][0] == "h3" and stack[-2][0] == "div"
            and any("blog_wrapper" in flags for _, flags in stack[:-2])):
        tag, flags = stack[-2]
        stack[-2] = (tag, flags | {"related"})


def _element_flags(tag, attrs):
    """Context tags this element itself opens. Ancestors are added by the parser."""
    a = attribute_map(attrs)
    flags = set()
    if "hidden" in a or re.search(r"visibility\s*:\s*hidden\b", a.get("style", ""), re.I):
        flags.add("hidden")
    if _DISPLAY_NONE.search(a.get("style", "")):
        flags.add("hidden")
    classes = [part.casefold() for part in a.get("class", "").split()]
    # Both open and closed panels carry the same utility classes. Only the
    # closed state activates the zero height that clips the panel contents.
    if (a.get("data-state") == "closed" and "overflow-hidden" in classes
            and "data-[state=closed]:h-0" in classes):
        flags.add("hidden")
    # Storefronts repeat model names in screen reader labels for quantity buttons.
    if any(name in classes for name in ("hide", "pf-hide", "hidden-product-link", "visually-hidden")):
        flags.add("hidden")
    if a.get("aria-hidden", "").strip().casefold() == "true":
        flags.add("hidden")
    blob = " ".join((a.get("class", ""), a.get("id", "")))
    if blog_wrapper(a):
        flags.add("blog_wrapper")
    if review_container(a):
        flags.add("review")
    if _CAROUSEL.search(blob) or "feature-carousel-section" in classes:
        flags.add("carousel")
    if RELATED_PRODUCTS.search(blob) or product_choice(tag, a):
        flags.add("related")
    if _FAQ.search(blob) or TAB_PANE.search(blob):
        flags.add("faq")
    if sku_breadcrumb(a) or _BREADCRUMB.search(" ".join((blob, a.get("aria-label", "")))):
        flags.add("breadcrumb")
    if purchase_bar(tag, a):
        flags.add("purchase_bar")
    if tag == "nav":
        flags.add("nav")
    if _COMPARE.search(blob):
        flags.add("compare")
    if tag == "table":
        flags.add("spec_table")
    if tag in _HEADINGS:
        flags.add(tag)
    return flags


class _DomText(HTMLParser):
    """html_to_text blocks, plus the context flags of the text that formed each line.

    The start/end chain matches tools/fetch.py `_Text`, so the stripped lines are
    the extractor lines. Flags are recorded only from elements that contributed
    non-whitespace characters, which keeps an empty hidden cell from tainting
    the rest of a row. `<head>` is skipped, and `<title>` is recorded aside.
    """

    SKIP = {"script", "style", "noscript", "svg", "head"}
    BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "br",
             "section", "table", "ul", "ol", "dt", "dd"}

    def __init__(self):
        super().__init__()
        self.out = []
        self.skip = 0
        self.line = ""
        self.line_flags = set()
        self.td = 0
        self.stack = []
        self.flags = frozenset()
        self.title_buf = None
        self.titles = []

    def _push(self, tag, attrs):
        flags = set(self.flags)
        flags.update(_element_flags(tag, attrs))
        self.flags = frozenset(flags)
        self.stack.append((tag, self.flags))

    def _pop(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] != tag:
                continue
            del self.stack[i:]
            break
        self.flags = self.stack[-1][1] if self.stack else frozenset()

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.title_buf = ""
        if tag in self.SKIP:
            self.skip += 1
        elif tag in ("td", "th"):
            self._push(tag, attrs)
            self.line += "    "
            self.td += 1
            return
        elif tag in self.BLOCK and not self.td:
            self.flush()
        elif self.td:
            self.line += " "
        # Void elements can break a line but never enclose its next words.
        if tag not in VOID_ELEMENTS:
            self._push(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "h3" and not self.skip:
            mark_blog_recommendations(self.stack, self.line)
        if tag == "title" and self.title_buf is not None:
            text = re.sub(r"\s+", " ", self.title_buf).strip()
            if text:
                self.titles.append(text)
            self.title_buf = None
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th"):
            self.td = max(0, self.td - 1)
        elif tag in self.BLOCK and not self.td:
            self.flush()
        self._pop(tag)

    def handle_data(self, data):
        if self.title_buf is not None:
            self.title_buf += data
        if self.skip:
            return
        chunk = re.sub(r"\s+", " ", data)
        self.line += chunk
        if chunk.strip():
            self.line_flags.update(self.flags)

    def flush(self):
        text = self.line.strip()
        if text:
            if search_echo(text):
                self.line_flags.add("search")
            self.out.append((text, frozenset(self.line_flags)))
        self.line = ""
        self.line_flags = set()


def index_document(data):
    """(line, flags) rows and title strings. Empty for PDF and for non-bytes."""
    if not data or data[:4] == b"%PDF":
        return [], []
    parser = _DomText()
    parser.feed(data.decode("utf-8", "replace"))
    parser.flush()
    return parser.out, parser.titles


def context_violation(flags, allow_own):
    """One hold for this occurrence, or None when the occurrence may be quoted.

    Hidden, customer review, carousel, FAQ, breadcrumb, title, nav, purchase bars, comparison and h2–h6 always
    hold. h1 and a spec table hold unless `allow_own` (the model's own OEM page
    or manual that passes the one-model guard).
    """
    if "hidden" in flags:
        return "quote is in a hidden element"
    if "review" in flags:
        return "quote is in a customer review"
    if "carousel" in flags:
        return "quote is in a carousel"
    if "search" in flags:
        return "quote repeats a search query"
    if "related" in flags:
        return "quote is in a related products block"
    if "faq" in flags:
        return "quote is in a faq or tab"
    if "breadcrumb" in flags:
        return "quote is in a breadcrumb"
    if "title" in flags:
        return "quote is in the document title"
    if "purchase_bar" in flags:
        return "quote is in a purchase bar"
    if "nav" in flags:
        return "quote is in a nav"
    if "compare" in flags:
        return "quote is in a comparison block"
    for level in ("h2", "h3", "h4", "h5", "h6"):
        if level in flags:
            return f"quote is a heading ({level})"
    if "h1" in flags and not allow_own:
        return "quote is an h1 outside the model's own page"
    if "spec_table" in flags and not allow_own:
        return "quote is in a spec table outside the model's own page"
    return None


def split_dom_violation(data, lines, pair, allow_own):
    """Both lines of a split type citation must be usable at the cited positions."""
    rows, _ = index_document(data)
    for label, number in zip(("code", "form"), pair):
        if not 1 <= number <= len(lines):
            return "type_basis line number is outside the extracted document"
        if number > len(rows) or rows[number - 1][0] != lines[number - 1]:
            return f"type_basis {label} line does not match the HTML context"
        issue = context_violation(rows[number - 1][1], allow_own)
        if issue:
            return f"type_basis {label} line {number}: {issue}"
    return None


def dom_violation(data, quote, allow_own=False, loc=None):
    """Hold reason when every extracted occurrence of `quote` is a held context.

    Use a matching line number to distinguish identical HTML occurrences.
    Otherwise return None when one occurrence is clean, when the quote is absent,
    or when the bytes are a PDF. A `<title>` match counts only when the quote
    is not also an extracted body line.
    """
    if not isinstance(quote, str) or not data or data[:4] == b"%PDF":
        return None
    rows, titles = index_document(data)
    match = _LINE_NO.fullmatch(str(loc or "").strip())
    if match:
        n = int(match.group(1))
        if 1 <= n <= len(rows) and rows[n - 1][0] == quote:
            return context_violation(rows[n - 1][1], allow_own)
    hits = [flags for text, flags in rows if text == quote]
    if not hits:
        folded = re.sub(r"\s+", " ", quote).strip()
        if folded and any(re.sub(r"\s+", " ", title).strip() == folded for title in titles):
            hits = [frozenset({"title"})]
        else:
            return None
    reason = None
    for flags in hits:
        hit = context_violation(flags, allow_own)
        if hit is None:
            return None
        if reason is None:
            reason = hit
    return reason


def pdf_loc_issue(data, lines, quote, loc):
    """PDF `line N` must be the 1-based extractor line equal to `quote`.

    None for non-PDF bytes, for a loc that does not name a single line, and
    when that line is exactly the quote. A quote sitting one slot above or
    below is off by one. `lines N and M` does not match.
    """
    if not data or data[:4] != b"%PDF" or not isinstance(quote, str):
        return None
    lines = list(lines or [])
    if isinstance(loc, bool) or loc is None:
        return None
    if isinstance(loc, int):
        text = f"line {loc}"
    else:
        text = str(loc).strip()
    # `lines N and M` is the split type_basis loc. It is not `line N`.
    if re.match(r"(?i)lines\s+\d+\s+and\s+\d+\Z", text):
        return None
    match = _LINE_NO.search(text)
    if not match:
        return None
    number = int(match.group(1))
    count = len(lines or [])
    if 1 <= number <= count and lines[number - 1] == quote:
        return None
    neighbor = None
    if 2 <= number <= count + 1 and lines[number - 2] == quote:
        neighbor = number - 1
    elif 0 <= number < count and lines[number] == quote:
        neighbor = number + 1
    if neighbor is not None:
        return f"loc line {number} is off by one; quote is line {neighbor}"
    if number < 1 or number > count:
        return f"loc line {number} is outside 1..{count}"
    return f"loc line {number} does not match the extracted line"
