#!/usr/bin/env python3
"""Unit tests for the type finder: what it offers as evidence and what it leaves out."""
import json, os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import type_finder as tf


def doc(typ, code="AZ4002"):
    return {"id": "acme-x", "kind": "model", "brand": "acme", "type": typ, "model_number": {"v": code}}


class TypeFinder(unittest.TestCase):
    def offers(self, typ, title, *lines, code="AZ4002"):
        data = f"<html><head><title>{title}</title></head><body>{''.join(f'<p>{x}</p>' for x in lines)}</body></html>".encode()
        return [c[0] for c in tf.candidates(doc(typ, code), data, list(lines), "oem_web")]

    def test_phrase_is_printed_text(self):
        for text, typ, want in (("Acme Cordless Stick Vacuum", "stick", "Stick Vacuum"), ("Glide 105 Vac Robot + Dock", "robot", "Robot"),
                                ("Carpet Cleaners | Acme", "carpet_cleaner", "Carpet Cleaners"), ("Hard Floor Spin Mop", "wet_clean", "Hard Floor Spin Mop"),
                                ("Acme Hard Floor Vacuum", "wet_clean", None), ("Acme Upright Vacuum", "stick", None)):
            self.assertEqual(tf.phrase(text, typ), want, text)

    def test_order(self):
        self.assertEqual(self.offers("upright", "Acme Upright Vacuum", "Model No. AZ4002", "AZ4002 Upright Vacuum"),
                         ["page title", "line 2", "line 1 and title", "line 2 and title", "lines 1 and 2"])

    def test_two_types_or_another_type_are_left_out(self):
        self.assertEqual(self.offers("wet_dry", "Acme Wet/Dry Vacuum", "Model No. AZ4002"), [])
        self.assertEqual(self.offers("stick", "Acme Upright Vacuum", "Model No. AZ4002"), [])

    def test_a_settling_line(self):
        self.assertEqual(self.offers("wet_dry", "Acme Wet/Dry Vacuum", "Model No. AZ4002", "For the garage and workshop"),
                         ["page title and line 2", "line 1, title and line 2"])
        self.assertEqual(self.offers("wet_clean", "Acme Wet/Dry Vacuum", "Model No. AZ4002", "For the garage and workshop"), [])

    def test_a_cover_with_the_type_on_its_own_line(self):
        self.assertEqual(self.offers("upright", "Acme", "Bagless Upright Vacuum", "Model/Modelo: AZ4002"), ["lines 2 and 1"])
        for line in ("Using Your Vacuum in Upright Mode", "More power than an upright vacuum", "Acme makes upright vacuums."):
            self.assertEqual(self.offers("upright", "Acme", line, "Model/Modelo: AZ4002"), [], line)

    def test_an_accessory_or_a_rating_is_no_code_line(self):
        for line in ("Acme Dust Bag for AZ4002, AZ4004", "AZ4002 is rated 4.9 out of 5 by 4.", "Free wand when you purchase AZ4002", "Main Cover for AZ4002"):
            self.assertEqual(self.offers("upright", "Acme Upright Vacuum", line), ["page title"] , line)
        self.assertEqual(self.offers("stick", "Acme 2in1 Cordless Stick + Hand Vacuum", "AZ4002 makes light work", "2in1 hand/stick design"), [])

    def test_a_line_must_say_it_about_the_model(self):
        for line in ("Experience the AZ4002, as it intuitively suggests zones to keep your robot vacuum away from tight spots",
                     "Traditional robot vacuums avoid rugs. The AZ4002 does not", "Saved from https://acme.com/az4002/robot-vacuum"):
            self.assertEqual(self.offers("robot", "Acme", line), [], line)
        self.assertEqual(self.offers("robot", "Acme", "AZ4002 | Robot Vac"), ["line 1"])


class ProductCategory(unittest.TestCase):
    def setUp(self):
        self.page = dict(doc("upright", "2817"), brand="bissell", id="bissell-2817")
        self.record = {"id": "2817", "currency": "USD", "type": {"item": True}, "c_bissellProductType": "finishedgood",
                       "c_productType": "finishedgood", "c_primaryCategoryDisplayName": "Upright Vacuums",
                       "primaryCategoryId": "products-vacuums-uprightvacuumcleanerstest"}
        self.source = {"source_type": "oem_web", "url": "https://web.archive.org/web/20250519030854id_/https://www.bissell.com/en-us/product/pet-vacuum-2817.html"}
        self.node = {"v": "Upright Vacuums", "quote": "Upright Vacuums"}
        self.label = "<h1>Pet Vacuum</h1><p>Model No. 2817</p>"

    def accepts(self, *, code="2817", queries=1, label=None, line=2, **fields):
        key = ["sdk", "/organizations/", "org", "/products/", code, {"id": code, "siteId": "bissell", "locale": "en-US", "currency": "USD"}]
        query = {"queryKey": key, "state": {"data": dict(self.record, **fields)}}
        state = {"__PRELOADED_STATE__": {"__reactQuery": {"queries": [query] * queries}}}
        data = ((label or self.label) + f'<script id="mobify-data" type="application/json">{json.dumps(state)}</script>').encode()
        lines = tf.quotes.extract_lines(data)
        return tf.quotes._bissell_upright(self.page, self.node, data, lines, line, self.source)

    def test_exact_product(self):
        self.assertTrue(self.accepts())
        self.assertTrue(self.accepts(primaryCategoryId="upright-vacuum-cleaners"))
        self.assertIn(("product data category, model line 2", "Upright Vacuums", "Upright Vacuums"),
                      tf.candidates(self.page, b"", ["Pet Vacuum", "Model No. 2817"], "oem_web"))

    def test_different_product_or_category(self):
        for change in (dict(code="2817F"), dict(id="2817F"), dict(code="281"), dict(queries=2), dict(queries=0),
                       dict(c_productType="part"), dict(c_bissellProductType="accessory"), dict(currency="CAD"),
                       dict(primaryCategoryId="wet-dry"), dict(c_primaryCategoryDisplayName="Handheld Vacuums")):
            self.assertFalse(self.accepts(**change), change)
        self.page["type"] = "handheld"
        self.assertFalse(self.accepts())

    def test_requires_visible_model_under_sole_heading(self):
        self.assertFalse(self.accepts(line=1))
        for label in (self.label.replace("2817", "2817F"), "<nav>" + self.label + "</nav>",
                      "<template>" + self.label + "</template>", self.label.replace("<p>", "<p hidden>"), self.label + "<h1>Another product</h1>"):
            self.assertFalse(self.accepts(label=label), label)

    def test_conflicting_title(self):
        self.assertTrue(self.accepts(label="<head><title>2817 Pet Vacuum</title></head>" + self.label))
        for title in ("Pet 2817F", "Pet Hair Eraser Vacuum 33A1B | BISSELL", "2817 Stick Vacuum", "Filter for 2817"):
            self.assertFalse(self.accepts(label=f"<head><title>{title}</title></head>" + self.label), title)
            self.assertFalse(self.accepts(label=self.label.replace("Pet Vacuum", title)), title)

    def test_source_and_exact_quote(self):
        for obj, key, bad in ((self.node, "quote", "Upright"), (self.node, "v", "Upright"), (self.page, "brand", "other"),
                              (self.source, "source_type", "manual_library"), (self.source, "url", self.source["url"].replace("2817.", "2817F.")),
                              (self.source, "url", self.source["url"].replace("bissell.com", "example.com"))):
            old, obj[key] = obj[key], bad
            self.assertFalse(self.accepts(), bad)
            obj[key] = old


if __name__ == "__main__":
    unittest.main()
