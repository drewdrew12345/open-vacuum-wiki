"""Numatic's two-line type proof is restricted to reviewed wet/dry machine pages."""
import unittest
from unittest.mock import patch

import verify_quotes as vq

MODEL = "Simplex One-Motored Model – WV570"
MODE = "Ready for Wet or Dry"
CHANGE = "All machines are wet or dry and users exchange a dry filter for wet safety float valve."


class NumaticMode(unittest.TestCase):
    def matches(self, *, subject=MODEL, title="WV570", mode=MODE, change=CHANGE, wrapper="{}",
                brand="numatic", typ="wet_dry", src="numatic-page", source_type="oem_web", checked=True):
        data = (f"<h1>{title}</h1><main>" + wrapper.format(
            f"<p>{subject}</p><p>{change}</p><p>{mode}</p>") + "</main>").encode()
        lines = vq.extract_lines(data)
        doc = {"brand": brand, "id": "numatic-wv570", "model_number": {"v": "WV570"}, "type": typ}
        node = {"src": src, "v": "Wet or Dry", "loc": "lines 2 and 4", "quote": subject}
        approved = {(doc["id"], src, 2, 4)} if checked else set()
        fails = []
        with patch.object(vq, "type_checked", return_value=approved):
            vq._split_type_basis(doc, "type_basis", node, data, lines, ["WV570"], {}, fails, source_type)
        return not fails

    def test_reviewed_modes(self):
        self.assertTrue(self.matches())
        self.assertTrue(self.matches(subject="The best-selling WV570 provides results be it wet or dry.",
                                     source_type="mfr_product_page_auto"))
        self.assertFalse(vq.form_word_in(MODE, "wet_dry"))
        self.assertFalse(self.matches(checked=False))

    def test_product(self):
        for wrong in ("WV57", "WV570B", "WVD570"):
            self.assertFalse(self.matches(title=wrong))
            self.assertFalse(self.matches(subject=MODEL.replace("WV570", wrong)))
        self.assertFalse(self.matches(subject="Filter for WV570"))
        self.assertFalse(self.matches(subject=MODEL + " except WV570"))
        self.assertFalse(self.matches(brand="other"))
        self.assertFalse(self.matches(src="other-page"))
        self.assertFalse(self.matches(typ="wet_clean"))
        self.assertFalse(self.matches(source_type="retailer_listing"))

    def test_meaning(self):
        for wrong in ("This bag fits WV570.", CHANGE.replace("All machines", "Some machines"),
                      CHANGE.replace("exchange", "do not exchange"), CHANGE + " Except WV570.",
                      CHANGE.replace("safety float valve", "mop pad")):
            self.assertFalse(self.matches(change=wrong), wrong)
        for mode in ("Not " + MODE, MODE + " filters", "Wet or dry"):
            self.assertFalse(self.matches(mode=mode))

    def test_context(self):
        for wrap in ("<nav>{}</nav>", "<div hidden>{}</div>", '<div class="related products">{}</div>'):
            self.assertFalse(self.matches(wrapper=wrap), wrap)


if __name__ == "__main__":
    unittest.main()
