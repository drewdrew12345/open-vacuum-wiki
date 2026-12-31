#!/usr/bin/env python3
"""Unit tests for the DOM preflight and PDF loc line numbers.

  python3 tools/test_dom_lint.py

Each held context is rejected. An h1 or a spec table is accepted only when the
caller marks the document as the model's own page. check_page applies that
mark for an OEM product page or official OEM manual that passes the one-model
guard, and it leaves a merge-base quote alone unless strict_dom is set.
PDF `line N` must be that extractor line. `lines N and M` is not `line N`.
"""
import hashlib, os, shutil, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dom_lint
import verify_quotes as vq


CATALOG = {"acme": [("acme-sban", "SBAN0"), ("acme-zx8", "ZX8")]}


def _html(body, title="SBAN0 Upright"):
    return (
        "<!doctype html><html><head><title>" + title + "</title></head><body>"
        + body + "</body></html>"
    ).encode()


def _line(data, fragment):
    hits = [ln for ln in vq.extract_lines(data) if fragment in ln]
    if len(hits) != 1:
        raise AssertionError(f"{fragment!r} matched {hits!r}")
    return hits[0]


def _pdf(lines):
    """Minimal PDF whose text lines are what pdftotext -layout returns."""
    blocks = []
    for i, line in enumerate(lines):
        blocks.append(f"BT /F1 12 Tf 72 {180 - i * 18} Td ({line}) Tj ET")
    stream = ("\n".join(blocks) + "\n").encode()
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 240]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
        b"4 0 obj<</Length " + str(len(stream)).encode() + b">>stream\n" + stream + b"endstream\nendobj\n"
        b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
        b"trailer<</Root 1 0 R>>\n%%EOF\n"
    )


def _model(quote, loc="line"):
    return {
        "kind": "model", "id": "acme-sban", "brand": "acme", "type": "upright",
        "model_number": {"v": "SBAN0", "src": "src", "loc": loc, "quote": quote},
        "sources": ["src"],
    }


def _fails(data, doc, source_type="oem_web", base_doc=None, strict_dom=False):
    sha = hashlib.sha256(data).hexdigest()
    tmp = tempfile.mkdtemp(prefix="vw-dom-")
    path = os.path.join(tmp, "by-sha256", sha)
    os.makedirs(os.path.dirname(path))
    with open(path, "wb") as handle:
        handle.write(data)
    old = os.environ.get("EVIDENCE_DIR")
    os.environ["EVIDENCE_DIR"] = tmp
    fails = []
    try:
        vq.check_page(
            doc,
            {"src": {"sha256": sha, "source_type": source_type}},
            {},
            fails,
            base_doc,
            CATALOG,
            strict_dom=strict_dom,
        )
    finally:
        if old is None:
            os.environ.pop("EVIDENCE_DIR", None)
        else:
            os.environ["EVIDENCE_DIR"] = old
        shutil.rmtree(tmp, ignore_errors=True)
    return fails


class DomLines(unittest.TestCase):
    def test_extracted_lines_match_the_quote_extractor(self):
        data = _html(
            "<h1>Model SBAN0 upright</h1>"
            "<p>Intro &amp; more</p>"
            '<table class="specs"><tr><td>Weight</td><td>4 kg</td></tr></table>'
            '<div class="hide"><p>Hidden note</p></div>'
            "<h3>Details <span>here</span></h3>"
        )
        rows, titles = dom_lint.index_document(data)
        self.assertEqual([text for text, _flags in rows], vq.extract_lines(data))
        self.assertEqual(titles, ["SBAN0 Upright"])


class DomHolds(unittest.TestCase):
    def _reason(self, body, fragment, allow_own=False, title="SBAN0 Upright"):
        data = _html(body, title=title)
        return dom_lint.dom_violation(data, _line(data, fragment), allow_own=allow_own)

    def test_hidden_contexts(self):
        cases = (
            ('<div style="display:none"><p>Model SBAN0 secret</p></div>', "display:none"),
            ('<p style="color:red; display: none">Model SBAN0 secret</p>', "display none spaced"),
            ('<p class="hide">Model SBAN0 secret</p>', "class hide"),
            ('<div class="Hide">Model SBAN0 secret</div>', "class Hide"),
            ('<div class="pf-hide"><p>Model SBAN0 secret</p></div>', "pf-hide"),
            ('<div aria-hidden="true"><p>Model SBAN0 secret</p></div>', "aria-hidden"),
        )
        for body, label in cases:
            self.assertIn("hidden element", self._reason(body, "secret") or "", label)

    def test_collapsed_panel_holds_only_its_clipped_occurrence(self):
        panel = ('<div role="region" data-state="{}" class="overflow-hidden '
                 'data-[state=closed]:h-0 data-[state=open]:h-auto">'
                 '<ul><li>Model SBAN0 upright</li></ul></div>')
        data = _html('<div data-state="closed"><button aria-expanded="false">Includes</button>'
                     + panel.format("closed") + '</div>' + panel.format("open")
                     + '<p>Model SBAN0 upright</p>')
        lines = vq.extract_lines(data)
        self.assertEqual(lines, ["Includes"] + ["Model SBAN0 upright"] * 3)
        for n, text in enumerate(lines, 1):
            reason = dom_lint.dom_violation(data, text, allow_own=True, loc=f"line {n}")
            self.assertEqual(reason, "quote is in a hidden element" if n == 2 else None)
        self.assertIn("form line 2", dom_lint.split_dom_violation(data, lines, (4, 2), True))
        self.assertIsNone(dom_lint.split_dom_violation(data, lines, (4, 3), True))

    def test_panel_state_or_clipping_class_alone_keeps_visible_text(self):
        for attrs in ('data-state="closed" class="overflow-hidden"',
                      'data-state="closed" class="data-[state=closed]:h-0"',
                      'class="overflow-hidden data-[state=closed]:h-0"',
                      'data-state="closed" class="overflow-hidden data-[state=closed]:h-0.5"'):
            with self.subTest(attrs=attrs):
                self.assertIsNone(self._reason(f'<div {attrs}><p>SBAN0 upright</p></div>', "SBAN0"))

    def test_recommendations_are_scoped_to_the_nested_blog_block(self):
        block = ('<div><h3>Related <span> Products</span></h3>'
                 '<div class="row d-lg-flex d-none"><div>Model SBAN0 upright</div></div>'
                 '<a href="/shop/example"><div>Model SBAN0 upright</div></a></div>')
        data = _html('<div class="blog_blog__abc"><p>Model SBAN0 upright</p>'
                     + block + '<p>Model SBAN0 upright</p></div>' + block)
        lines = vq.extract_lines(data)
        occurrences = [n for n, line in enumerate(lines, 1) if line == "Model SBAN0 upright"]
        self.assertEqual(len(occurrences), 6)
        for n, held in zip(occurrences, (False, True, True, False, False, False)):
            reason = dom_lint.dom_violation(data, lines[n - 1], allow_own=True, loc=f"line {n}")
            self.assertEqual(reason, "quote is in a related products block" if held else None)

    def test_model_controls_and_store_recommendations_are_not_evidence(self):
        data = _html('<ul><li><a class="form-control current" class="Model-Link">'
                     '<img aria-hidden="true"><div>SBAN0 upright</div></a></li></ul>'
                     '<section class="shop store-recommendations"><p>upright</p></section>'
                     '<p>SBAN0 upright</p><a class="model-link">SBAN0</a>')
        lines = vq.extract_lines(data)
        self.assertEqual(lines, ["SBAN0 upright", "upright", "SBAN0 upright", "SBAN0"])
        self.assertIn("related products", dom_lint.dom_violation(data, lines[0], True, "line 1"))
        self.assertIsNone(dom_lint.dom_violation(data, lines[2], True, "line 3"))
        self.assertIn("form line 2", dom_lint.split_dom_violation(data, lines, (4, 2), True))
        self.assertIsNone(dom_lint.split_dom_violation(data, lines, (4, 3), True))

    def test_mobile_purchase_bar_does_not_hide_body_or_partial_class_matches(self):
        data = _html('<div class="PRODUCTS-TOP" class="products-drop extra">'
                     '<div><span>Model SBAN0 upright</span></div><p>upright</p></div>'
                     '<div class="products-top"><p>Model SBAN0 upright</p></div>'
                     '<div class="products-drop products-top-note">SBAN0</div>')
        lines = vq.extract_lines(data)
        self.assertEqual(lines, ["Model SBAN0 upright", "upright", "Model SBAN0 upright", "SBAN0"])
        self.assertIn("purchase bar", dom_lint.dom_violation(data, lines[0], True, "line 1"))
        self.assertIsNone(dom_lint.dom_violation(data, lines[2], True, "line 3"))
        self.assertIn("form line 2", dom_lint.split_dom_violation(data, lines, (4, 2), True))
        self.assertIsNone(dom_lint.split_dom_violation(data, lines, (4, 3), True))

    def test_product_variant_labels_and_options_are_not_evidence(self):
        data = _html('<div><label v-track-click:select_product_model="{}">SBAN0</label></div>'
                     '<div><select class="custom AS-product-variant"><option>upright</option></select></div>'
                     '<p><label class="form-check-label" for="warranty">SBAN0</label></p>'
                     '<p><select class="as-product-variant-note"><option>upright</option></select></p>')
        lines = vq.extract_lines(data)
        self.assertEqual(lines, ["SBAN0", "upright", "SBAN0", "upright"])
        self.assertIn("code line 1", dom_lint.split_dom_violation(data, lines, (1, 4), True))
        self.assertIn("form line 2", dom_lint.split_dom_violation(data, lines, (3, 2), True))
        self.assertIsNone(dom_lint.split_dom_violation(data, lines, (3, 4), True))

    def test_search_queries_are_held_even_on_an_own_page(self):
        data = _html('<h1>Results for &quot;SBAN0&quot;</h1>'
                     '<div>34 item(s) found for "<span>SBAN0 upright</span>"</div>'
                     '<p>Test results for "SBAN0 upright"</p>')
        lines = vq.extract_lines(data)
        self.assertEqual(len(lines), 3)
        for text in lines[:2]:
            self.assertIn("search query", dom_lint.dom_violation(data, text, True))
        self.assertIsNone(dom_lint.dom_violation(data, lines[2], True))

    def test_review_containers_hold_even_on_the_own_page(self):
        for marker in ('class="DM_reviews_summary"', 'class="DM_goodReviews"',
                       'class="DM_good-reviews"', 'class="DM_good-reviews-new"',
                       'class="DM_gr-reviewList"', 'id="js-panelReviewsList"',
                       'class="reviewsItem vcr-show"', 'class="x" class="JS-ReviewsContent"',
                       'class="review_ai"', 'class="review_ai_content"',
                       'class="jdgm-rev__body"', 'id="judgeme_product_reviews"',
                       'class="jdgm-rev" class="content"', 'class="jdgm-ssr-reviews__list"',
                       'id="looxReviews"', 'class="loox-review-body"',
                       'class="bazaarvoice-review-display"', 'itemprop="reviewBody description"',
                       'data-bv-show="Reviews"',
                       'itemprop="review"', 'itemtype="https://schema.org/Review/"'):
            with self.subTest(marker=marker):
                body = f'<div {marker}><p>Model SBAN0 upright</p></div>'
                self.assertIn("customer review", self._reason(body, "Model SBAN0", allow_own=True))

    def test_review_metadata_does_not_hide_ordinary_product_copy(self):
        body = ('<meta itemprop="reviewBody" content="User comment"><input hidden>'
                '<div class="jdgm-rev"><p>Customer comment</p></div>'
                '<img aria-hidden="true"><br class="hide">'
                '<p class="preview DM_gt-reviews reviewsItem-count" data-bv-show="inline_rating" '
                'itemprop="reviewCount">Model SBAN0 upright</p>')
        self.assertIsNone(self._reason(body, "Model SBAN0"))

    def test_html_hidden_attribute_and_inline_visibility(self):
        for attr in ("hidden", 'style="visibility: hidden !important"'):
            with self.subTest(attr=attr):
                body = f'<div {attr}><p>Model SBAN0 upright</p></div>'
                self.assertIn("hidden element", self._reason(body, "Model SBAN0"))

    def test_class_hideaway_is_not_hidden(self):
        self.assertIsNone(self._reason('<p class="hideaway">Model SBAN0 shown</p>', "shown"))

    def test_aria_hidden_false_is_not_hidden(self):
        self.assertIsNone(self._reason('<p aria-hidden="false">Model SBAN0 shown</p>', "shown"))

    def test_carousels(self):
        for name in ("swiper-wrapper", "swiper-slide", "embla-carousel", "slick-slide"):
            body = f'<div class="{name}"><p>Model SBAN0 slide</p></div>'
            self.assertIn("carousel", self._reason(body, "slide") or "", name)

    def test_storefront_wrappers_only_hold_the_cited_copy(self):
        for token, reason in (("feature-carousel-section", "carousel"), ("hidden-product-link", "hidden"),
                              ("sku-crumb-box", "breadcrumb"), ("sku-crumb-item", "breadcrumb")):
            with self.subTest(token=token):
                data = _html(f'<div class="row" class="top {token.upper()}"><span>SBAN0</span></div>'
                             f'<p><a class="{token}">upright</a></p>'
                             f'<p class="{token}-note">SBAN0</p><p>upright</p>')
                lines = vq.extract_lines(data)
                self.assertEqual(lines, ["SBAN0", "upright", "SBAN0", "upright"])
                self.assertIn(reason, dom_lint.dom_violation(data, lines[0], True, "line 1"))
                self.assertIsNone(dom_lint.dom_violation(data, lines[2], True, "line 3"))
                self.assertIn("code line 1", dom_lint.split_dom_violation(data, lines, (1, 4), True))
                self.assertIn("form line 2", dom_lint.split_dom_violation(data, lines, (3, 2), True))
                self.assertIsNone(dom_lint.split_dom_violation(data, lines, (3, 4), True))

    def test_faq_and_tabs(self):
        for name in ("faq", "ndev-faq", "product-tabs", "gf_restabs"):
            body = f'<div class="{name}"><p>Model SBAN0 question</p></div>'
            self.assertIn("faq or tab", self._reason(body, "question") or "", name)

    def test_breadcrumb_title_nav_and_compare(self):
        self.assertIn(
            "breadcrumb",
            self._reason('<ol class="breadcrumb"><li>Model SBAN0 crumb</li></ol>', "crumb") or "",
        )
        self.assertIn(
            "breadcrumb",
            self._reason('<nav aria-label="Breadcrumb"><p>Model SBAN0 crumb</p></nav>', "crumb") or "",
        )
        self.assertIn("nav", self._reason("<nav><p>Model SBAN0 here</p></nav>", "here") or "")
        self.assertIn(
            "comparison",
            self._reason('<div id="compareHtml"><p>Model SBAN0 versus</p></div>', "versus") or "",
        )
        self.assertIn(
            "comparison",
            self._reason('<div class="compare"><p>Model SBAN0 versus</p></div>', "versus") or "",
        )
        data = _html("<p>Intro only</p>", title="Model SBAN0 upright")
        self.assertNotIn("Model SBAN0 upright", vq.extract_lines(data))
        self.assertEqual(
            dom_lint.dom_violation(data, "Model SBAN0 upright", allow_own=True),
            "quote is in the document title",
        )

    def test_subheadings_are_rejected_on_the_models_own_page(self):
        for level in ("h2", "h3", "h4", "h5", "h6"):
            data = _html(f"<{level}>Model SBAN0 section</{level}>")
            quote = _line(data, "section")
            self.assertEqual(
                dom_lint.dom_violation(data, quote, allow_own=True),
                f"quote is a heading ({level})",
                level,
            )

    def test_h1_and_spec_table_follow_the_own_page_flag(self):
        heading = _html("<h1>Model SBAN0 upright</h1><p>Weight 4 kg</p>")
        h1 = _line(heading, "Model SBAN0 upright")
        self.assertIsNone(dom_lint.dom_violation(heading, h1, allow_own=True))
        self.assertEqual(
            dom_lint.dom_violation(heading, h1, allow_own=False),
            "quote is an h1 outside the model's own page",
        )
        table = _html('<table class="specs"><tr><td>Weight</td><td>4 kg</td></tr></table>')
        spec = _line(table, "4 kg")
        self.assertIsNone(dom_lint.dom_violation(table, spec, allow_own=True))
        self.assertEqual(
            dom_lint.dom_violation(table, spec, allow_own=False),
            "quote is in a spec table outside the model's own page",
        )

    def test_hidden_spec_table_stays_hidden_on_the_own_page(self):
        data = _html('<div class="hide"><table><tr><td>Weight 4 kg</td></tr></table></div>')
        quote = _line(data, "Weight")
        self.assertIn("hidden element", dom_lint.dom_violation(data, quote, allow_own=True))

    def test_body_paragraph_is_clean(self):
        data = _html("<p>Model SBAN0 upright vacuum</p>")
        quote = _line(data, "upright vacuum")
        self.assertIsNone(dom_lint.dom_violation(data, quote, allow_own=False))

    def test_a_clean_copy_of_a_hidden_line_is_not_a_hold(self):
        data = _html('<p class="hide">Model SBAN0</p><p>Model SBAN0</p>')
        self.assertIsNone(dom_lint.dom_violation(data, "Model SBAN0", allow_own=False))

    def test_pdf_bytes_are_not_a_dom_hold(self):
        data = _pdf(["Model SBAN0 upright"])
        self.assertIsNone(dom_lint.dom_violation(data, "Model SBAN0 upright", allow_own=False))


class OwnPage(unittest.TestCase):
    def test_h1_passes_on_oem_product_page_and_manual(self):
        data = _html("<h1>Model SBAN0 upright</h1>")
        quote = _line(data, "Model SBAN0")
        for source_type in ("oem_web", "oem_manual", "mfr_product_page_auto"):
            self.assertEqual(_fails(data, _model(quote), source_type=source_type), [], source_type)

    def test_h1_rejected_for_other_source_types(self):
        data = _html("<h1>Model SBAN0 upright</h1>")
        quote = _line(data, "Model SBAN0")
        for source_type in ("oem_spec_sheet", "dealer_spotcheck"):
            fails = _fails(data, _model(quote), source_type=source_type)
            self.assertTrue(any("h1 outside" in reason for _p, _f, reason in fails), (source_type, fails))

    def test_h1_rejected_when_another_model_is_on_the_page(self):
        data = _html("<h1>Model SBAN0 upright</h1><p>Also see ZX8</p>")
        quote = _line(data, "Model SBAN0 upright")
        fails = _fails(data, _model(quote), source_type="oem_manual")
        self.assertTrue(any("h1 outside" in reason for _p, _f, reason in fails), fails)

    def test_h2_rejected_on_the_official_manual(self):
        data = _html("<h2>Model SBAN0 upright</h2><p>Weight 4 kg</p>")
        quote = _line(data, "Model SBAN0")
        fails = _fails(data, _model(quote), source_type="oem_manual")
        self.assertEqual(
            [(field, reason) for _page, field, reason in fails],
            [("model_number", "quote is a heading (h2)")],
        )

    def test_spec_table_passes_on_the_own_page(self):
        data = _html(
            "<p>Model SBAN0 upright vacuum</p>"
            '<table class="specs"><tr><td>Weight</td><td>4 kg</td></tr></table>'
        )
        doc = _model(_line(data, "Model SBAN0 upright"))
        doc["specs"] = {
            "weight_kg": {"v": "4", "src": "src", "loc": "line", "quote": _line(data, "4 kg")},
        }
        for source_type in ("oem_web", "oem_manual"):
            self.assertEqual(_fails(data, doc, source_type=source_type), [], source_type)

    def test_spec_table_rejected_on_a_multi_model_page(self):
        data = _html(
            "<p>Model SBAN0 upright vacuum</p>"
            "<p>Model ZX8 upright vacuum</p>"
            "<table><tr><td>SBAN0 weight 4 kg</td></tr></table>",
            title="SBAN0 and ZX8",
        )
        doc = _model(_line(data, "Model SBAN0 upright"))
        doc["specs"] = {
            "weight_kg": {"v": "4", "src": "src", "loc": "line", "quote": _line(data, "SBAN0 weight")},
        }
        fails = _fails(data, doc, source_type="oem_web")
        self.assertTrue(
            any(field == "specs.weight_kg" and "spec table" in reason for _p, field, reason in fails),
            fails,
        )
        self.assertFalse(any(field == "model_number" for _p, field, _r in fails), fails)

    def test_line_number_disambiguates_a_customer_copy(self):
        data = _html('<div class="jdgm-rev"><p>Model SBAN0</p></div><p>Model SBAN0</p>')
        doc = _model("Model SBAN0", "line 1")
        self.assertTrue(any("customer review" in why for _, _, why in _fails(data, doc)))
        self.assertEqual(_fails(data, _model("Model SBAN0", "line 2")), [])
        self.assertEqual(_fails(data, _model("Model SBAN0")), [])
        self.assertEqual(_fails(data, doc, base_doc=doc), [])
        self.assertTrue(_fails(data, doc, base_doc=doc, strict_dom=True))

    def test_quantity_button_labels_cannot_supply_model_or_form(self):
        data = _html('<div><button><span class="extra" class="Visually-Hidden">'
                     'Increase quantity for <b>SBAN0 upright</b></span></button></div>'
                     '<p class="visually-hidden-note">SBAN0 upright</p>'
                     '<p>SBAN0 upright<span class="visually-hidden"> </span></p>')
        label, body, empty = vq.extract_lines(data)
        self.assertEqual(label, "Increase quantity for SBAN0 upright")
        doc = _model(label, "line 1")
        doc["type_basis"] = dict(doc["model_number"], v="upright")
        fails = _fails(data, doc)
        self.assertEqual({field for _, field, why in fails if "hidden element" in why},
                         {"model_number", "type_basis"})
        self.assertEqual(_fails(data, _model(body, "line 2")), [])
        self.assertEqual(_fails(data, _model(empty, "line 3")), [])

    def test_accessory_is_not_evidence_of_machine_type(self):
        for kind, text in (("ash_vacuum", "replacement filter for an ash vacuum"),
                           ("vacuum_dustpan", "touchless vacuum dustpan replacement filters")):
            with self.subTest(kind=kind):
                line = "SBAN0 " + text
                doc = _model(line, "line 1")
                doc["type"] = kind
                doc["type_basis"] = dict(doc["model_number"], v=kind)
                failures = _fails(_html(f"<p>{line}</p>"), doc, strict_dom=True)
                self.assertTrue(any(field == "type_basis" and "form word" in reason
                                    for _, field, reason in failures), failures)

    def test_split_type_requires_both_exact_html_positions(self):
        for marker in ('class="jdgm-rev"', 'class="faq"', 'hidden', 'class="visually-hidden"',
                       'class="swiper-slide"',
                       'data-bv-show="reviews"', 'class="caty-tabs__pane"', 'class="relate-products"'):
            with self.subTest(marker=marker):
                data = _html(f'<div {marker}><p>SBAN0</p><p>Upright vacuum</p></div>'
                             '<p>SBAN0</p><p>Upright vacuum</p>')
                doc = _model("SBAN0", "line 3")
                for n, m, reason in ((1, 4, "code line 1"), (3, 2, "form line 2"), (3, 4, None)):
                    doc["type_basis"] = {"v": "Upright", "quote": "SBAN0", "src": "src",
                                         "loc": f"lines {n} and {m}"}
                    fails = _fails(data, doc)
                    if reason:
                        self.assertTrue(any(reason in why for _, _, why in fails), fails)
                        self.assertEqual(_fails(data, doc, base_doc=doc), [])
                        self.assertTrue(_fails(data, doc, base_doc=doc, strict_dom=True))
                    else:
                        self.assertEqual(fails, [])

    def test_hidden_quote_is_a_check_page_failure(self):
        data = _html('<p class="hide">Model SBAN0 upright</p>')
        fails = _fails(data, _model(_line(data, "Model SBAN0")), source_type="oem_manual")
        self.assertTrue(any("hidden element" in reason for _p, _f, reason in fails), fails)

    def test_multi_model_h1_alias_is_a_hold_and_still_evidenced(self):
        data = _html(
            "<h1>Turbo Team</h1><p>Item# SBAN0</p><p>Also see ZX8</p>",
            title="Shop",
        )
        lines = vq.extract_lines(data)
        heading = next(ln for ln in lines if ln == "Turbo Team")
        item = next(ln for ln in lines if "Item#" in ln)
        patterns = vq.brand_code_patterns(["SBAN0", "ZX8"])
        self.assertTrue(vq.heading_alias_evidence(data, "Turbo Team", ["SBAN0"], patterns))
        self.assertFalse(vq.single_model_document(data, lines, ["SBAN0"], ["ZX8"], patterns))
        doc = _model(item)
        doc["aliases"] = [{"v": "Turbo Team", "src": "src", "quote": heading}]
        fails = _fails(data, doc, source_type="oem_web")
        alias = [reason for _p, field, reason in fails if str(field).startswith("aliases")]
        self.assertTrue(any("h1 outside" in reason for reason in alias), fails)
        self.assertFalse(any("not evidenced" in reason for reason in alias), fails)

    def test_merge_base_quote_is_left_alone_until_strict_dom(self):
        data = _html("<h2>Model SBAN0 upright</h2>")
        doc = _model(_line(data, "Model SBAN0"))
        self.assertEqual(_fails(data, doc, base_doc=doc), [])
        fails = _fails(data, doc, base_doc=doc, strict_dom=True)
        self.assertTrue(any("heading (h2)" in reason for _p, _f, reason in fails), fails)
        changed = _fails(data, doc, base_doc=_model("Model SBAN0 old quote"))
        self.assertTrue(any("heading (h2)" in reason for _p, _f, reason in changed), changed)


class PdfLocLine(unittest.TestCase):
    def test_exact_line_off_by_one_and_pair_loc(self):
        data = _pdf(["Model SBAN0 upright", "Weight 4 kg", "Dust capacity 0.8 L"])
        lines = vq.extract_lines(data)
        quote = next(ln for ln in lines if "Weight" in ln)
        number = lines.index(quote) + 1
        self.assertGreater(number, 1)
        self.assertLess(number, len(lines))
        self.assertIsNone(dom_lint.pdf_loc_issue(data, lines, quote, f"line {number}"))
        self.assertIsNone(dom_lint.pdf_loc_issue(data, lines, quote, number))
        for stated in (number - 1, number + 1):
            reason = dom_lint.pdf_loc_issue(data, lines, quote, f"line {stated}")
            self.assertIn("off by one", reason or "", stated)
            self.assertIn(f"quote is line {number}", reason or "", stated)
        self.assertIn("outside", dom_lint.pdf_loc_issue(data, lines, quote, f"line {len(lines) + 5}"))
        self.assertIsNone(dom_lint.pdf_loc_issue(data, lines, quote, f"lines {number} and {number + 1}"))
        self.assertIsNone(dom_lint.pdf_loc_issue(data, lines, quote, "line"))
        self.assertIsNone(dom_lint.pdf_loc_issue(data, lines, quote, "p.1"))
        # A line number in range that is not the quote and not a neighbor.
        far = 1 if number > 2 else len(lines)
        if abs(far - number) > 1:
            reason = dom_lint.pdf_loc_issue(data, lines, quote, f"line {far}")
            self.assertIn("does not match", reason or "")

    def test_html_loc_is_not_checked(self):
        data = _html("<p>Model SBAN0 one</p><p>Weight 4 kg</p>")
        lines = vq.extract_lines(data)
        quote = _line(data, "Weight")
        self.assertIsNone(dom_lint.pdf_loc_issue(data, lines, quote, "line 1"))
        doc = _model(_line(data, "Model SBAN0"))
        doc["specs"] = {"weight_kg": {"v": "4", "src": "src", "loc": "line 1", "quote": quote}}
        fails = _fails(data, doc, source_type="oem_manual")
        self.assertFalse(
            any("off by one" in reason or "does not match the extracted line" in reason
                for _p, _f, reason in fails),
            fails,
        )

    def test_check_page_flags_a_pdf_off_by_one(self):
        data = _pdf(["Model SBAN0 upright", "Weight 4 kg", "Dust capacity 0.8 L"])
        lines = vq.extract_lines(data)
        quote = next(ln for ln in lines if "SBAN0" in ln)
        number = lines.index(quote) + 1
        exact = _model(quote, loc=f"line {number}")
        self.assertEqual(_fails(data, exact, source_type="oem_manual"), [])
        stated = number + 1 if number < len(lines) else number - 1
        missed = _model(quote, loc=f"line {stated}")
        fails = _fails(data, missed, source_type="oem_manual")
        self.assertTrue(any("off by one" in reason for _p, _f, reason in fails), fails)
        self.assertTrue(any(f"quote is line {number}" in reason for _p, _f, reason in fails), fails)


def run():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run())
