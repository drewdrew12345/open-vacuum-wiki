#!/usr/bin/env python3
"""Unit tests for PDF Title single-model detection and alias evidence.

  python3 tools/test_alias_quotes.py

The PDF pass: a Title whose first token is the page's model code is one model, so
later slash-separated segments are not other model tokens. The alias pass: the alias
is in the primary heading and the model code is on the Item# or model line directly
beneath it. Directly beneath is the next non-blank block within three blocks.
Same-line alias+code evidence still passes. Guarded ancestors (class, id, or data-*
matching the guard pattern, or data-carousel) reject the heading and the Item# line.
check_page accepts an alias on that evidence.
"""
import hashlib, os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_quotes as vq


def _patterns(*codes):
    return vq.brand_code_patterns(codes)


def _html(body):
    return (
        "<!doctype html><html><head><title>Shop</title></head><body>"
        + body + "</body></html>"
    ).encode()


def _pdf(title, lines):
    """Minimal PDF whose Title metadata and text lines are what pdfinfo/pdftotext return."""
    blocks = []
    for i, line in enumerate(lines):
        blocks.append(f"BT /F1 12 Tf 72 {180 - i * 18} Td ({line}) Tj ET")
    stream = ("\n".join(blocks) + "\n").encode()
    title_b = title.encode("utf-8")
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 240]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
        b"4 0 obj<</Length " + str(len(stream)).encode() + b">>stream\n" + stream + b"endstream\nendobj\n"
        b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
        b"6 0 obj<</Title (" + title_b + b")>>endobj\n"
        b"trailer<</Root 1 0 R/Info 6 0 R>>\n%%EOF\n"
    )


class PdfTitleSingleModel(unittest.TestCase):
    PATTERNS = _patterns("SBAN0", "SVZE0", "Classic C2", "Guard M1", "ZX8")

    def test_pass_first_token_is_model_code(self):
        """Slash segments after the page's own code are a path, not other models."""
        for title, code in (
            ("SBAN0 41/USA/ClassicC1/Turbo Team/P/LOWE", "SBAN0"),
            ("SVZE0 33/CDN/GuardM1/Cat&Dog/P/OBSW", "SVZE0"),
        ):
            cleaned = vq.pdf_title_model_text(title, [code])
            self.assertNotIn("/", cleaned, title)
            self.assertFalse(vq.foreign_model_tokens(cleaned, self.PATTERNS, [code]), title)
            data = _pdf(title, [f"Model {code} upright", "Weight 4 kg"])
            lines = vq.extract_lines(data)
            # The unsanitized title is a foreign token. The single-model test ignores the path.
            self.assertTrue(vq.foreign_model_tokens(title, self.PATTERNS, [code]), title)
            self.assertTrue(
                vq.single_model_document(
                    data, lines, [code], ["Classic C2", "Guard M1", "ZX8"], self.PATTERNS),
                title)

    def test_reject_first_token_is_not_the_model(self):
        title = "NOTE 41/USA/ClassicC1/Turbo Team/P/LOWE"
        data = _pdf(title, ["Model SBAN0 upright", "Weight 4 kg"])
        lines = vq.extract_lines(data)
        self.assertIn("/", vq.pdf_title_model_text(title, ["SBAN0"]))
        self.assertFalse(
            vq.single_model_document(data, lines, ["SBAN0"], ["ZX8"], self.PATTERNS))

    def test_reject_other_model_outside_the_slash_path(self):
        title = "SBAN0 ZX8 41/USA/ClassicC1/Turbo Team/P/LOWE"
        cleaned = vq.pdf_title_model_text(title, ["SBAN0"])
        self.assertIn("ZX8", cleaned)
        self.assertNotIn("ClassicC1", cleaned)
        data = _pdf(title, ["Model SBAN0 upright", "Weight 4 kg"])
        lines = vq.extract_lines(data)
        self.assertFalse(
            vq.single_model_document(data, lines, ["SBAN0"], ["ZX8"], self.PATTERNS))

    def test_reject_other_model_in_the_body(self):
        title = "SBAN0 41/USA/ClassicC1/Turbo Team/P/LOWE"
        data = _pdf(title, ["Model SBAN0 upright", "Also see ZX8"])
        lines = vq.extract_lines(data)
        self.assertFalse(
            vq.single_model_document(data, lines, ["SBAN0"], ["ZX8"], self.PATTERNS))

    def test_reject_html_title_is_not_pdf_metadata(self):
        """The same path in an HTML title is still another model token."""
        title = "SBAN0 41/USA/ClassicC1/Turbo Team/P/LOWE"
        data = (
            f"<html><head><title>{title}</title></head><body>"
            "<p>Model SBAN0 upright</p><p>Weight 4 kg</p></body></html>"
        ).encode()
        lines = vq.extract_lines(data)
        self.assertFalse(
            vq.single_model_document(data, lines, ["SBAN0"], ["ZX8"], self.PATTERNS))

    def test_spec_quote_passes_on_the_pdf(self):
        title = "SBAN0 41/USA/ClassicC1/Turbo Team/P/LOWE"
        data = _pdf(title, ["Model SBAN0 upright", "Weight 4 kg"])
        lines = vq.extract_lines(data)
        model_line = next(ln for ln in lines if "SBAN0" in ln)
        weight = next(ln for ln in lines if "Weight" in ln)
        sha = hashlib.sha256(data).hexdigest()
        tmp = tempfile.mkdtemp(prefix="vw-alias-pdf-")
        path = os.path.join(tmp, "by-sha256", sha)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        old = os.environ.get("EVIDENCE_DIR")
        os.environ["EVIDENCE_DIR"] = tmp
        try:
            doc = {
                "kind": "model", "id": "acme-sban", "brand": "acme", "type": "upright",
                "model_number": {"v": "SBAN0", "src": "sheet", "quote": model_line},
                "type_basis": {"v": "upright", "src": "sheet", "quote": model_line},
                "specs": {"weight_kg": {"v": "4", "src": "sheet", "quote": weight}},
                "sources": ["sheet"],
            }
            reg = {"sheet": {"sha256": sha}}
            catalog = {"acme": [("acme-classic", "Classic C2"), ("acme-sban", "SBAN0"), ("acme-zx8", "ZX8")]}
            fails = []
            vq.check_page(doc, reg, {}, fails, catalog=catalog)
        finally:
            if old is None:
                os.environ.pop("EVIDENCE_DIR", None)
            else:
                os.environ["EVIDENCE_DIR"] = old
        spec = [item for item in fails if item[1].startswith("specs.")]
        self.assertEqual(spec, [], fails)


class OtherModelNames(unittest.TestCase):
    def other(self, text, own, others):
        return vq._other_model_in(text, own, others, vq.brand_code_patterns(own + others))

    def test_own_full_name_is_not_the_shorter_model(self):
        own, others = ["FLOOR ONE S7 ARTIST"], ["FLOOR ONE S7", "FLOOR ONE S7 PRO"]
        self.assertFalse(self.other("FLOOR ONE S7 ARTIST SERIES", own, others))
        self.assertTrue(self.other("FLOOR ONE S7 ARTIST and FLOOR ONE S7", own, others))
        self.assertTrue(self.other("FLOOR ONE S7 PRO", own, others))

    def test_longer_name_is_another_model(self):
        self.assertTrue(self.other("FLOOR ONE S7 ARTIST", ["FLOOR ONE S7"], ["FLOOR ONE S7 ARTIST"]))

    def test_version_in_a_printed_file_name_is_not_a_model(self):
        own, others = ["NV360"], ["MV14", "NV750"]
        self.assertFalse(self.other("NV360_series_IB_E_Mv14", own, others))
        self.assertTrue(self.other("MV14", own, others))
        self.assertTrue(self.other("NV360_NV750_Series_Mv14", own, others))
        self.assertTrue(self.other("NV360_750_Series_Mv14", own, others))
        self.assertFalse(self.other("NV360Series_IB_E_REV_Mv10_200421", own, others))
        self.assertTrue(self.other("NV360BBB_Series_IB_Mv3", own, others))

    def test_phone_step_and_battery_numbers_are_not_models(self):
        self.assertFalse(self.other("at 1-800-282-2886.", ["NEW400"], ["800"]))
        self.assertTrue(self.other("Eureka 800 upright", ["NEW400"], ["800"]))
        self.assertFalse(self.other("clean the E2-5\u2014Reinstall the roller", ["F25"], ["E25"]))
        self.assertFalse(self.other("E2-5 : Remettez le rouleau", ["F25"], ["E25"]))
        self.assertTrue(self.other("Roborock E2-5", ["F25"], ["E25"]))
        self.assertFalse(self.other("use RVBAT850 battery packs", ["RV700"], ["RV750"]))
        self.assertTrue(self.other("RV750 and RVBAT850", ["RV700"], ["RV750"]))

    def test_masked_number_of_this_model(self):
        own, others = ["FLOOR ONE S5 STEAM", "SW100400US"], ["SW200300US"]
        self.assertFalse(self.other("Model SW100400US, SW10******", own, others))
        self.assertTrue(self.other("Model SW20******", own, others))


class AliasEvidence(unittest.TestCase):
    CODES = ["SBAN0"]
    PATTERNS = _patterns("SBAN0", "ZX9", "ZX8")

    def test_pass_heading_and_item_line(self):
        for item in ("Item# SBAN0", "Item # SBAN0", "Item No. SBAN0", "Model SBAN0", "Model: SBAN0"):
            data = _html(f"<h1>Turbo Team</h1><p>{item}</p>")
            lines = vq.extract_lines(data)
            self.assertTrue(
                vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS), item)
            self.assertFalse(
                vq.same_line_alias_evidence(lines, "Turbo Team", self.CODES), item)
            self.assertTrue(
                vq.alias_evidence(data, lines, "Turbo Team", self.CODES, self.PATTERNS), item)

    def test_pass_product_title_when_there_is_no_h1(self):
        data = _html('<div class="product-title">Turbo Team</div><p>Item# SBAN0</p>')
        self.assertTrue(vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS))

    def test_pass_real_heading_beside_a_carousel(self):
        """A carousel heading is not the primary heading. The product h1 still counts."""
        data = _html(
            '<div class="carousel"><h1>Other Vacuum</h1><p>Item# ZX8</p></div>'
            "<h1>Turbo Team</h1><p>Item# SBAN0</p>"
        )
        self.assertTrue(vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS))
        self.assertFalse(vq.heading_alias_evidence(data, "Other Vacuum", self.CODES, self.PATTERNS))

    def test_pass_same_line_unchanged_inside_a_rejected_region(self):
        """Same-line alias+code evidence does not consult heading guards."""
        data = _html(
            '<div class="carousel"><h1>ZX9 and ZX8</h1>'
            "<p>Turbo Team Item# SBAN0</p></div>"
        )
        lines = vq.extract_lines(data)
        self.assertTrue(vq.same_line_alias_evidence(lines, "Turbo Team", self.CODES))
        self.assertFalse(vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS))
        self.assertTrue(vq.alias_evidence(data, lines, "Turbo Team", self.CODES, self.PATTERNS))

    def _guard(self, wrapper_class):
        data = _html(
            f'<div class="{wrapper_class}"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>'
        )
        lines = vq.extract_lines(data)
        self.assertFalse(
            vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS), wrapper_class)
        self.assertFalse(
            vq.alias_evidence(data, lines, "Turbo Team", self.CODES, self.PATTERNS), wrapper_class)

    def test_reject_carousel(self):
        self._guard("carousel")
        self._guard("product-carousel")

    def test_reject_also_viewed(self):
        self._guard("also viewed")
        self._guard("also-viewed")

    def test_reject_related_product(self):
        self._guard("related-product")
        self._guard("related-products")

    def test_reject_listing_card(self):
        self._guard("listing-card")

    def test_reject_primary_heading_names_two_models(self):
        # The code is only on the next line, so this is not same-line evidence.
        for heading in ("ZX9 and ZX8", "ZX9 / ZX8"):
            data = _html(f"<h1>{heading}</h1><p>Item# SBAN0</p>")
            lines = vq.extract_lines(data)
            self.assertIsNone(vq.evidenced_primary_heading(data, self.CODES, self.PATTERNS), heading)
            self.assertFalse(
                vq.heading_alias_evidence(data, "ZX9", self.CODES, self.PATTERNS), heading)
            self.assertFalse(
                vq.alias_evidence(data, lines, "ZX9", self.CODES, self.PATTERNS), heading)

    def test_reject_item_line_not_directly_beneath(self):
        data = _html("<h1>Turbo Team</h1><p>On sale now</p><p>Item# SBAN0</p>")
        lines = vq.extract_lines(data)
        self.assertFalse(vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS))
        self.assertFalse(vq.alias_evidence(data, lines, "Turbo Team", self.CODES, self.PATTERNS))

    def test_reject_broad_guard_tokens(self):
        """class/id/data-* values, not a fixed list, and data-carousel with any value."""
        for wrapper in (
            '<div class="alsoViewed"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div class="ALSO VIEWED"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div class="recommendations"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div class="product-card"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div class="Sponsored"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div id="listing-card"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div data-module="related"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div data-carousel><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div data-carousel="off"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div data-related-products="1"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div data-also-viewed><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div data-recommendations="x"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
            '<div data-carousel-item="2"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
        ):
            data = _html(wrapper)
            self.assertFalse(
                vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS), wrapper)

    def test_other_attributes_do_not_guard(self):
        """title text, and a data-* name that does not match the guard pattern, are not guards."""
        for wrapper in (
            '<div title="carousel related sponsored recommend">'
            "<h1>Turbo Team</h1><p>Item# SBAN0</p></div>",
            '<div data-product-id="sku"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>',
        ):
            data = _html(wrapper)
            self.assertTrue(
                vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS), wrapper)

    def test_reject_item_line_inside_a_guard(self):
        """The heading can be clean and the Item# line still has to be unguarded."""
        data = _html(
            "<h1>Turbo Team</h1>"
            '<div class="product-card"><p>Item# SBAN0</p></div>'
        )
        self.assertFalse(vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS))

    def test_whitespace_blocks_within_distance(self):
        """Two whitespace blocks then the item line is three blocks and still beneath."""
        data = _html("<h1>Turbo Team</h1><p> </p><p> </p><p>Item# SBAN0</p>")
        self.assertTrue(vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS))

    def test_reject_whitespace_past_max_distance(self):
        """Three whitespace blocks push the item line past the three-block window."""
        data = _html("<h1>Turbo Team</h1><p> </p><p> </p><p> </p><p>Item# SBAN0</p>")
        self.assertFalse(vq.heading_alias_evidence(data, "Turbo Team", self.CODES, self.PATTERNS))

    def test_whitespace_does_not_hide_a_guard_or_a_heading(self):
        hidden_guard = _html(
            "<h1>Turbo Team</h1><p> </p><div class=\"sponsored\"></div><p>Item# SBAN0</p>"
        )
        hidden_text = _html(
            "<h1>Turbo Team</h1><p> </p><p>On sale now</p><p>Item# SBAN0</p>"
        )
        intervening_heading = _html(
            "<h1>Turbo Team</h1><h2>Model SBAN0</h2>"
        )
        self.assertFalse(vq.heading_alias_evidence(hidden_guard, "Turbo Team", self.CODES, self.PATTERNS))
        self.assertFalse(vq.heading_alias_evidence(hidden_text, "Turbo Team", self.CODES, self.PATTERNS))
        self.assertFalse(
            vq.heading_alias_evidence(intervening_heading, "Turbo Team", self.CODES, self.PATTERNS))


def _check_page(data, doc, catalog, base_doc=None):
    sha = hashlib.sha256(data).hexdigest()
    tmp = tempfile.mkdtemp(prefix="vw-alias-html-")
    path = os.path.join(tmp, "by-sha256", sha)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    old = os.environ.get("EVIDENCE_DIR")
    os.environ["EVIDENCE_DIR"] = tmp
    fails = []
    try:
        vq.check_page(
            doc,
            {"page": {"sha256": sha, "source_type": "oem_web"}},
            {},
            fails,
            base_doc,
            catalog,
        )
    finally:
        if old is None:
            os.environ.pop("EVIDENCE_DIR", None)
        else:
            os.environ["EVIDENCE_DIR"] = old
    return fails


class CheckPageAlias(unittest.TestCase):
    """check_page uses alias_evidence, so a heading is enough without a single-model sheet."""

    CATALOG = {"acme": [("acme-sban", "SBAN0"), ("acme-zx8", "ZX8")]}

    def _doc(self, alias_quote, model_quote):
        return {
            "kind": "model", "id": "acme-sban", "brand": "acme", "type": "upright",
            "model_number": {"v": "SBAN0", "src": "page", "quote": model_quote},
            "aliases": [{"v": "Turbo Team", "src": "page", "quote": alias_quote}],
            "sources": ["page"],
        }

    def test_heading_evidence_accepts_the_alias(self):
        """Heading evidence on this model's own page.

        The h1 is allowed by the DOM preflight because the document names only
        SBAN0. A page that also names ZX8 is a DOM hold; test_dom_lint covers
        that. Alias evidence itself does not require the single-model guard.
        """
        data = _html("<h1>Turbo Team</h1><p>Item# SBAN0</p>")
        lines = vq.extract_lines(data)
        heading = next(ln for ln in lines if ln == "Turbo Team")
        item = next(ln for ln in lines if "Item#" in ln)
        self.assertTrue(vq.single_model_document(
            data, lines, ["SBAN0"], ["ZX8"], _patterns("SBAN0", "ZX8")))
        fails = _check_page(data, self._doc(heading, item), self.CATALOG)
        alias = [item for item in fails if str(item[1]).startswith("aliases")]
        self.assertEqual(alias, [], fails)

    def test_same_line_evidence_accepts_the_alias(self):
        data = _html("<p>Turbo Team Item# SBAN0</p>")
        lines = vq.extract_lines(data)
        quote = next(ln for ln in lines if "Turbo Team" in ln)
        fails = _check_page(data, self._doc(quote, quote), self.CATALOG)
        alias = [item for item in fails if str(item[1]).startswith("aliases")]
        self.assertEqual(alias, [], fails)

    def test_reject_alias_without_heading_or_same_line(self):
        data = _html("<h1>Turbo Team</h1><p>On sale now</p>")
        lines = vq.extract_lines(data)
        heading = next(ln for ln in lines if ln == "Turbo Team")
        sale = next(ln for ln in lines if "sale" in ln)
        fails = _check_page(data, self._doc(heading, sale), self.CATALOG)
        alias = [item for item in fails if str(item[1]).startswith("aliases")]
        evidenced = [item for item in alias if "alias is not evidenced by the model code" in item[2]]
        self.assertEqual(len(evidenced), 1, fails)

    def test_reject_guarded_heading_in_check_page(self):
        data = _html(
            '<div class="carousel"><h1>Turbo Team</h1><p>Item# SBAN0</p></div>'
        )
        lines = vq.extract_lines(data)
        heading = next(ln for ln in lines if ln == "Turbo Team")
        item = next(ln for ln in lines if "Item#" in ln)
        fails = _check_page(data, self._doc(heading, item), self.CATALOG)
        alias = [item for item in fails if str(item[1]).startswith("aliases")]
        self.assertEqual(len(alias), 1, fails)

    def test_alias_unchanged_from_main_keeps_passing(self):
        """check_page did not enforce aliases before, so an existing claim stays passing."""
        data = _html("<h1>Turbo Team</h1><p>On sale now</p>")
        lines = vq.extract_lines(data)
        heading = next(ln for ln in lines if ln == "Turbo Team")
        sale = next(ln for ln in lines if "sale" in ln)
        doc = self._doc(heading, sale)
        fails = _check_page(data, doc, self.CATALOG, base_doc=doc)
        alias = [item for item in fails if str(item[1]).startswith("aliases")]
        self.assertEqual(alias, [], fails)

    def test_changed_alias_still_needs_evidence(self):
        data = _html("<h1>Turbo Team</h1><p>On sale now</p>")
        lines = vq.extract_lines(data)
        heading = next(ln for ln in lines if ln == "Turbo Team")
        sale = next(ln for ln in lines if "sale" in ln)
        doc = self._doc(heading, sale)
        base = self._doc("Turbo Team old quote", sale)
        fails = _check_page(data, doc, self.CATALOG, base_doc=base)
        alias = [item for item in fails if str(item[1]).startswith("aliases")]
        evidenced = [item for item in alias if "alias is not evidenced by the model code" in item[2]]
        self.assertEqual(len(evidenced), 1, fails)

    def _single(self, body, own="HNV215", others=("HNV115",)):
        data = _html(body)
        patterns = vq.brand_code_patterns([own, *others, "VBF900"])
        return vq.single_model_document(data, vq.extract_lines(data), [own], list(others) + ["VBF900"], patterns)

    def test_listed_replacement_filter_is_a_part(self):
        page = "<h1>Hand Vac HNV215</h1><p>Washable filter (VBF10)</p><p>Replacement Filters %s</p>"
        self.assertTrue(self._single(page % "VBF10"))
        self.assertTrue(self._single(page % "VBF10, VBF20"))
        self.assertFalse(self._single("<h1>Hand Vac HNV215</h1><p>Washable filter (VBF10)</p>"))  # nothing says it is a part
        self.assertFalse(self._single(page % "VBF10 for HNV115"))
        self.assertFalse(self._single(page % "VBF900"))  # a vacuum on record stays a vacuum
        self.assertFalse(self._single(page % "VBF10" + "<p>Also see HNV115</p>"))

    def test_labelled_model_line_names_the_page(self):
        menu = "".join(f"<p>Menu entry {chr(65 + n % 26) * 3}</p>" for n in range(90))
        self.assertFalse(self._single(menu + "<p>For HNV215 owners</p>"))
        self.assertTrue(self._single(menu + "<p>Model No. HNV215</p><p>Weight 3 lb</p>"))
        self.assertFalse(self._single(menu + "<p>Model No. HNV215</p><p>Model No. QX900</p>"))
        self.assertFalse(self._single(menu + "<p>Model No. HNV215</p><p>Works like HNV115</p>"))
        self.assertTrue(self._single(menu + "<p>HNV215</p><p>Weight 3 lb</p>"))
        self.assertFalse(self._single(menu + "<p>HNV215</p><p>HNV115</p>"))

    def test_model_number_heading_is_not_rejected(self):
        """An h1 model_number quote on the model's own page stays accepted.

        The DOM preflight allows that h1. h2–h6 are rejected; test_dom_lint
        covers them. heading_hits still sees the line.
        """
        data = _html("<h1>Model SBAN0</h1><p>Weight 4 kg</p>")
        lines = vq.extract_lines(data)
        heading = next(ln for ln in lines if "SBAN0" in ln)
        self.assertIn("h1", vq.heading_hits(data, heading))
        doc = {
            "kind": "model", "id": "acme-sban", "brand": "acme", "type": "upright",
            "model_number": {"v": "SBAN0", "src": "page", "quote": heading},
            "sources": ["page"],
        }
        fails = _check_page(data, doc, self.CATALOG)
        model = [item for item in fails if item[1] == "model_number"]
        self.assertEqual(model, [], fails)


def run():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run())
