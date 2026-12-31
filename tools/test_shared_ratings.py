"""A checked common reading never authorizes another page, line, unit or edition."""
import unittest
from unittest.mock import patch

import shared_ratings
import verify_quotes


class SharedRatings(unittest.TestCase):
    def setUp(self):
        self.lines = ["Technical Details     2", "TECHNICAL DETAILS", " Cord length   39 feet",
                      "Weight 8.2/8.3/8.7 kg", "#91303AM 300 MECHANICAL - Gray", "#91313AM 350 MECHANICAL - Gray"]
        self.source = {"sha256": "saved", "source_type": "oem_manual"}
        self.doc = {"kind": "model", "id": "sebo-300", "brand": "sebo", "type": "upright",
                    "model_number": {"v": "91303AM"}, "name": "SEBO 300 Mechanical", "sources": ["manual"]}
        self.node = {"src": "manual", "loc": "line 3", "v": "39", "unit": "ft", "quote": self.lines[2]}
        self.table = dict(source="manual", heading="TECHNICAL DETAILS", start=2, end=4,
                          rows=[3], sha256="saved", why="300 and 350 share a cord rating.")
        check = patch.object(shared_ratings, "checked", return_value={("sebo-300", "manual"): (self.table, 5)})
        check.start()
        self.addCleanup(check.stop)

    def accepts(self, field="specs.cord_length_ft", **change):
        return shared_ratings.supports(self.doc, field, {**self.node, **change}, self.source, self.lines)

    def test_verified_line_only(self):
        self.assertTrue(self.accepts())
        self.assertFalse(self.accepts(unit="m"))
        self.assertFalse(self.accepts(v="38"))
        self.assertFalse(self.accepts(quote=self.lines[2].strip()))
        self.assertFalse(self.accepts(loc="line 4"))
        self.assertFalse(self.accepts("specs.hose_length_ft"))
        self.assertFalse(self.accepts("type_basis"))
        self.table["end"] = 2
        self.assertFalse(self.accepts())

    def test_missing_page_or_wrong_article(self):
        for line in ["", "#91303AM 300 MECHANICAL PRO - Gray", "#91303AMX 300 MECHANICAL - Gray",
                     "#91313AM 350 MECHANICAL - Gray", "#91303AM 350 MECHANICAL - Gray"]:
            self.lines[4] = line
            self.assertFalse(self.accepts(), line)

    def test_two_tables(self):
        for other in ["TECHNICAL DETAILS", "Technical Data", "SPECIFICATIONS", "TECHNICAL DETAILS - POWER HEAD"]:
            self.lines[0] = other
            self.assertFalse(self.accepts(), other)
        self.lines[0] = ""
        self.lines[1] = self.table["heading"] = "TECHNICAL DETAILS - VACUUM TECHNICAL DETAILS - POWER HEAD"
        self.assertFalse(self.accepts())

    def test_multiple_or_restricted_readings(self):
        for text in ["Cord length 39 feet / 40 feet", "Cord length 39 feet (350 MECHANICAL)",
                     "Cord length 39 feet except on Boost", "Power head cord length 39 feet",
                     "Cord length 39 feet 12 m", "Cord length 39 feet for the USA only"]:
            self.lines[2] = text
            self.assertFalse(self.accepts(quote=text), text)
        self.assertFalse(self.accepts("specs.weight_lb", quote=self.lines[3], loc="line 4", v="8.2", unit="kg"))

    def test_pinned_manual(self):
        self.assertFalse(self.accepts(src="other-manual"))
        self.source["source_type"] = "oem_web"
        self.assertFalse(self.accepts())
        self.source.update(source_type="oem_manual", sha256="changed")
        self.assertFalse(self.accepts())

    def test_setting_must_be_explicit(self):
        self.lines[2] = "Running time max. power: 7 min."
        row = dict(v="7", unit="min", quote=self.lines[2])
        self.assertFalse(self.accepts("specs.runtime_min", **row))
        self.assertTrue(self.accepts("specs.runtime_min", note="At maximum power.", **row))

    def test_beko_full_code(self):
        self.doc.update(brand="beko", name="Beko VCS 5125 AB", model_number={"v": "VCS 5125 AB"})
        self.lines[4] = "VCS 5125 AB"
        self.lines[2] = "Power : 750 W"
        row = dict(v="750", unit="W", quote=self.lines[2])
        self.assertTrue(self.accepts("specs.motor_power_w", **row))
        self.lines[4] = "VCS 5125 AR"
        self.assertFalse(self.accepts("specs.motor_power_w", **row))

    def test_quote_verifier(self):
        doc = {**self.doc, "specs": {"cord_length_ft": self.node}}
        def errors(data):
            failures = []
            with patch.object(verify_quotes, "extract_lines", return_value=self.lines), \
                    patch.object(verify_quotes, "single_model_document", return_value=False):
                verify_quotes.check_page(doc, {"manual": self.source}, {"saved": data}, failures, strict_dom=True)
            return failures
        self.assertEqual(errors(b"%PDF-fixture"), [])
        self.lines[0] = "TECHNICAL DETAILS"
        self.assertIn("spec quote does not contain the model code", str(errors(b"%PDF-fixture")))


if __name__ == "__main__":
    unittest.main()
