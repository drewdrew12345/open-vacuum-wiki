#!/usr/bin/env python3
"""ECOVACS's accessory cards: a part counts only for a robot its own "Compatible with" line names in full.

  python3 tools/test_fit_cards.py
"""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dom_lint
import fit_cards as F
import verify_quotes as vq

BAG = "Antibacterial* Dust Bag for X9/X8/T80 OMNI/T30C"
SIDE = "ARClean Anti-Tangle Side Brush for T80 OMNI/T30C"
PAGE = (f"<html><head><title>DEEBOT X9 PRO OMNI</title></head><body><h1>DEEBOT X9 PRO OMNI</h1><p>Text.</p>"
        f"<h4>{BAG}</h4><p>Compatible with X9 PRO OMNI/X8 PRO OMNI/T80 OMNI/T50 Family/T30C</p><p>$19.99$24.99</p><p>LEARN MORE</p>"
        f"<p>Compatible with T80 OMNI/T30C</p><h4>{SIDE}</h4><p>$11.99</p><p>LEARN MORE</p>"
        "<p>Compatible with T80 OMNI</p><h4>T80 Half Year Accessories Kit</h4><p>$123.96</p>"
        "<p>Compatible with T80 OMNI</p><h4>Main Brush for T80 without a price</h4><p>LEARN MORE</p>"
        "<nav><p>Compatible with T80 OMNI</p><h4>Main Brush for T80</h4><p>$9.99</p></nav></body></html>").encode()
LINES = vq.extract_lines(PAGE)


def at(text, after=0):
    return LINES.index(text, after) + 1


def claim(name=BAG, fits="Compatible with X9 PRO OMNI/X8 PRO OMNI/T80 OMNI/T50 Family/T30C", v=None):
    return {"v": v or name, "quote": name, "src": "ecovacs-a", "loc": f"line {at(name)}, fits line {at(fits)}"}


def check(code="DEEBOT X9 PRO OMNI", given=None, group="consumables", what="bag", name="replacement_name", data=PAGE, brand="ecovacs", source="ecovacs-a", kind="oem_web"):
    given = given or claim()
    entry = {("kind" if group == "consumables" else "category"): what, name: given}
    page = {"brand": brand, "name": code, "model_number": {"v": code}, group: [entry]}
    return F.problems(f"{group}[0].{name}", given, page, data, LINES, dom_lint.index_document(PAGE)[0], source, kind)


class FitCards(unittest.TestCase):
    def test_deebot_highlights(self):
        model = "DEEBOT X50 PRO OMNI"
        url = "https://www.ecovacs.com/us/shop/deebot-robotic-vacuum-cleaner/deebot-x50-pro-omni"
        title = model + " Automated Vacuum Cleaner (30,000Pa Suction, 10.63 inch Long Roller Mop, BLAST)"
        power = "BLAST Cleaning System: 30000Pa suction with increased airflow."
        mop = "OZMO ROLLER 3.0: 10.6 inch long roller mop and self-washing."

        def errors(body=power, heading=title, code=model, brand="ecovacs", link=url, field="suction_pa",
                   before="", after="", value="30,000", unit="Pa", source_type="oem_web"):
            raw = f"<html><head><title>{heading}</title></head><body><h1>{heading}</h1><h2>Key Features</h2>{before}<p>{body}</p>{after}</body></html>".encode()
            doc = {"kind": "model", "brand": brand, "type": "robot", "model_number": {"v": code}}
            lines = vq.extract_lines(raw)
            h = next(i for i, (_, flags) in enumerate(dom_lint.index_document(raw)[0], 1) if "h1" in flags)
            node = {"loc": f"line {h}, DEEBOT highlight {lines.index(body)+1}", "v": value, "unit": unit, "quote": heading}
            failures = []
            vq._deebot_highlight(doc, "specs." + field, node, raw, lines, {}, {"source_type": source_type, "url": link}, failures)
            return failures

        self.assertEqual(errors(), [])
        self.assertEqual(errors(mop, field="mopping", value="Long Roller Mop", unit=None), [])
        for kw in (dict(heading=title.replace(" PRO", "")), dict(heading=title.replace("PRO", "PRO MAX")),
                   dict(body=power.replace("30000", "15000")), dict(body="Not " + power), dict(body=power + " Except X50."),
                   dict(body=mop), dict(before="<h2>Compare</h2>"), dict(before="<nav>", after="</nav>"),
                   dict(before="<p>DEEBOT OTHER</p>"), dict(brand="other"), dict(field="battery"),
                   dict(source_type="retailer"), dict(link=url + "-plus"), dict(value="300"), dict(unit="kPa")):
            self.assertTrue(errors(**kw), kw)

    def test_loc(self):
        self.assertEqual(F.card_loc("line 4, fits line 5"), (4, 5))
        for loc in ("line 4", "line 4, model line 5", "fits line 5", None):
            self.assertIsNone(F.card_loc(loc))

    def test_both_orders(self):
        self.assertEqual(check(), [])
        side = claim(SIDE, "Compatible with T80 OMNI/T30C")
        self.assertEqual(check("DEEBOT T80 OMNI", side, "parts", "other") + check("DEEBOT T30C", side, "parts", "other"), [])

    def test_only_a_robot_named_in_full(self):
        for code in ("DEEBOT X9", "DEEBOT X9S PRO OMNI", "DEEBOT X8", "DEEBOT T50 OMNI", "DEEBOT T50", "DEEBOT T80", "DEEBOT T80S OMNI", "DEEBOT T30", "DEEBOT PRO OMNI"):
            self.assertIn("does not name this robot", check(code)[0], code)

    def test_plus_is_part_of_the_name(self):
        self.assertEqual(F.plain("DEEBOT N8+"), F.plain("N8 PLUS"))
        self.assertNotEqual(F.plain("DEEBOT N8+"), F.plain("N8"))

    def test_not_a_list(self):
        for line in ("Not compatible with X9 PRO OMNI", "Compatible with X9 PRO OMNI, except the EU version", "Works with X9 PRO OMNI"):
            self.assertEqual(F.fits(line), set(), line)

    def test_kinds(self):
        self.assertIn("another kind", check(what="filter")[0])
        for name in ("X5 PRO OMNI Antibacterial Buddy Kit", "Cleaning Solution 1L * 2", "X1 Accessories Kit (Side Brush, Filter)", "Cover for X9 Dust Bag", "Air Freshener for X9", "Main Brush", "Dual Side Brushes (White)"):
            self.assertIsNone(F.kind(name), name)
        for name, what in (("Antibacterial roller mop for X9", ("consumables", "mop_pad")), ("Rubber brush for X2", ("parts", "brush_roll")),
                           ("Side Brushes (Black) for X1", ("parts", "other")), ("9 pcs Antibacterial* Filters for N10", ("consumables", "filter"))):
            self.assertEqual(F.kind(name), what)

    def test_wrong_lines(self):
        first, fits = at(BAG), at("Compatible with X9 PRO OMNI/X8 PRO OMNI/T80 OMNI/T50 Family/T30C")
        for n, m in ((first, fits + 3), (fits, first), (first, first), (0, 1), (len(LINES), len(LINES) + 1)):
            self.assertTrue(check(given={**claim(), "loc": f"line {n}, fits line {m}"}), (n, m))
        self.assertIn("does not match", check(given=claim(v="Dust Bag"))[0])
        bare = "Main Brush for T80 without a price"
        self.assertIn("with a price", check("DEEBOT T80 OMNI", {**claim(), "v": bare, "quote": bare, "loc": f"line {at(bare)}, fits line {at(bare) - 1}"}, "parts", "brush_roll")[0])

    def test_selling_points_between_the_name_and_the_price(self):
        card = ["T50/N50", "Compatible with DEEBOT T50 PRO OMNI/ N50 OMNI/T30S PRO PLUS", "Antibacterial Filter for DEEBOT T50/N50", "Perfect Fit for Your Robot", "Purify the discharged air", "AUD19.90", "LEARN MORE"]
        self.assertTrue(F.card(card, 3, 2))
        self.assertFalse(F.card(card, 1, 2))  # the label above is not the name
        self.assertFalse(F.card(card, 4, 2))
        self.assertFalse(F.card(card[:-1] + ["Next"], 3, 2))  # not a card without its button
        self.assertFalse(F.card(card[:5] + ["LEARN MORE", "AUD19.90", "LEARN MORE"], 3, 2))  # the price is the next card's
        self.assertFalse(F.card(card[:4] + ["Dust Bag for T50", "AUD19.90", "LEARN MORE"], 3, 2))
        self.assertFalse(F.card(card[:3] + ["A selling point"] * 7 + card[5:], 3, 2))
        self.assertFalse(F.card(["Antibacterial Filter for T50", "Compatible with T50 OMNI", "Text", "$9.99", "LEARN MORE"], 1, 2))  # only the second order

    def test_a_cleaning_tank_and_a_side_brush_are_two_parts(self):
        lines = ["X12S/T90S", "Compatible with X12S OmniCyclone / T90S OMNI", "Replaceable Cleaning Tank-for X12S/T90S", "$29.99", "LEARN MORE", "Side Brush for X12S", "Compatible with X12S OmniCyclone", "$9.99", "x"]
        doc = {"brand": "ecovacs", "name": "ECOVACS DEEBOT X12S OmniCyclone", "model_number": {"v": "DEEBOT X12S OmniCyclone"}}
        self.assertEqual([(g, e["category"], e["name"]) for g, e in F.find(doc, [("ecovacs-us", lines, "US")])], [("parts", "other", "Cleaning tank"), ("parts", "other", "Side brush")])
        self.assertIsNone(F.kind("Cleaning Solution for X12 tank"))

    def test_menu(self):
        name = "Main Brush for T80"
        self.assertIn("visible body", check("DEEBOT T80 OMNI", {**claim(), "v": name, "quote": name, "loc": f"line {at(name)}, fits line {at(name) - 1}"}, "parts", "brush_roll")[0])

    def test_field_and_source(self):
        self.assertIn("without a part number", check(name="part_number")[0])
        for other in ({"brand": "yeedi"}, {"source": "amazon-a"}, {"kind": "retailer_listing"}, {"data": b"%PDF-1.4"}):
            self.assertIn("ECOVACS's own pages", check(**other)[0])

    def test_find_prefers_a_single_us_pack(self):
        lines = ["6 pcs Dust Bags for T30C", "Compatible with T30C", "$39.98", "Dust Bags for T30C", "Compatible with T30C", "$19.99", "x"]
        found = F.find({"brand": "ecovacs", "name": "DEEBOT T30C", "model_number": {"v": "DEEBOT T30C"}}, [("ecovacs-uk", ["Dust Bags UK", "Compatible with T30C", "£18.99", "x"], "UK"), ("ecovacs-us", lines, "US")])
        self.assertEqual([(g, e["kind"], e["replacement_name"]["v"], e["replacement_name"]["loc"]) for g, e in found], [("consumables", "bag", "Dust Bags for T30C", "line 4, fits line 5")])


if __name__ == "__main__":
    unittest.main(verbosity=1)
