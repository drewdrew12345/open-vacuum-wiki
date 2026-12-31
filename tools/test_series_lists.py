import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dom_lint
import series_lists
import verify_quotes as vq

URL = "https://web.archive.org/web/20250919123715id_/https://www.bissell.com/en-us/product/brush-roll-for-select-pet-hair-eraser-vacuums-1616277.html"
HEADING = "Brush Roll for Select Pet Hair Eraser Vacuums"
TEXT = '<p class="a">Brush Roll for\r\n select Pet Hair Eraser Vacuum Cleaners including Series - 2281, 2475,\r\n 2461 and 27909.</p>\r\n<p>To replace the brush see 2087.</p>'


def page(heading=HEADING, number="1616277", text=TEXT, ident="1616277", more=()):
    state = [{"state": {"data": {"currency": "USD", "id": i, "stock": 3, "longDescription": t}}} for i, t in ((ident, text), *more)]
    return (f"<html><head><title>{heading}</title></head><body><h1>{heading}</h1><p>Model No. {number}</p><p>$28.01</p>"
            f'<script id="mobify-data" type="application/json">{json.dumps(state, separators=(",", ":"))}</script></body></html>').encode()


def doc(number="2281", v="1616277", category="brush_roll"):
    return {"kind": "model", "id": "bissell-x", "brand": "bissell", "model_number": {"v": number}, "parts": [{"category": category, "name": "Brush roll", "part_number": {"v": v}}]}


def check(data, d=None, field="parts[0].part_number", url=URL, others=(), series=None, source_type="oem_web"):
    d = d or doc()
    lines, rows = vq.extract_lines(data), dom_lint.index_document(data)[0]
    n = next(i for i, text in enumerate(lines, 1) if text.startswith("Model No."))
    claim = {"v": d["parts"][0]["part_number"]["v"], "quote": lines[n - 1], "loc": f"line {n}, part data series {series or d['model_number']['v']}"}
    return series_lists.problems(field, claim, d, data, lines, rows, others, url, source_type)


class SeriesLists(unittest.TestCase):
    def test_good_page(self):
        for number in ("2281", "2475", "2461", "27909"):
            self.assertEqual(check(page(), doc(number)), [], number)

    def test_the_number_must_be_listed(self):
        for number in ("2281F", "22811", "2087", "2790", "1616277"):
            self.assertTrue(check(page(), doc(number)), number)
        self.assertTrue(check(page(), series="2475"))
        self.assertTrue(check(page(text="<p>Does not fit Series 2281.</p>")))
        self.assertTrue(check(page(text="<p>Fits all Pet Hair Eraser vacuums except series 2281.</p>")))
        self.assertTrue(check(page(text="<p>Replaces part 2281.</p>")))
        self.assertTrue(check(page(ident="1616278")))  # the data is another product's
        self.assertTrue(check(page(text="<p>Brush roll.</p>", more=(("1604545", "<p>Series 2281.</p>"),))))

    def test_the_page_must_be_this_part(self):
        self.assertTrue(check(page(), url=URL.replace("1616277", "1616278")))
        self.assertTrue(check(page(), url="https://www.example.com/en-us/product/brush-1616277.html"))
        self.assertTrue(check(page(), doc(v="1616278")))
        self.assertTrue(check(page(), doc(category="hose")))
        self.assertTrue(check(page(), others=("1616277",)))
        self.assertTrue(check(page(), {**doc(), "brand": "hoover"}))
        self.assertTrue(check(page(), source_type="retailer"))
        self.assertTrue(check(page(), field="specs.weight_lb"))

    def test_lists(self):
        for text, want in (("Series 1332, 1320, 14522.", "1320 1332 14522"), ("Clean Tank for SpotClean Models 5207 series, 7786 series, 9749 series and 1570 series.", "1570 5207 7786 9749"),
                           ("Cordless Max Series 2554, 2590 and CrossWave X7.", "2554 2590"), ("Upright - Series 1650, 2281 and Lift-Off - Model 2087 Series.", "1650 2087 2281"),
                           ("Fits the 1650 and 2281 series.", "1650 2281"), ("Little Green, Series 2513.", "2513"), ("Series 2281. Part 1618845. Made in 2024.", "2281"), ("Model 2281F only.", "2281F"),
                           ("Select CrossWave, 2 pack, 1868", ""), ("Fits models of 2015.", ""), ("Series 2281-A", "")):
            self.assertEqual(sorted(series_lists.series(page(text=f"<p>{text}</p>"), "1616277")), sorted(want.split()), text)

    def test_mixed_model_lists_keep_every_suffix(self):
        text = "Series Models 1770, 2090, 76R9, 2085, and 2089 only. Series 18P03, 86T3. Series, 2897, 3070. Series-1422."
        data = page(text=f"<p>{text}</p>")
        self.assertEqual(series_lists.series(data, "1616277"),
                         set("1770 2090 76R9 2085 2089 18P03 86T3 2897 3070 1422".split()))
        for code in ("76R9", "18P03", "2089"):
            self.assertFalse(check(data, doc(code)))
        for code in ("18P0", "18P03A", "208", "2085F"):
            self.assertTrue(check(data, doc(code)))
        for word in ("2281+", "2281 Plus", "2281 +", "2281-1", "22811X", "2281F", "2281a"):
            for sentence in (f"Series {word}", f"Models 1840, {word}, 2475", f"{word} series"):
                self.assertTrue(check(page(text=f"<p>{sentence}</p>")), sentence)

    def test_select_models_and_variants_next_to_the_base(self):
        for text in ("Fits select models.", "Select models in this range. See 2281 below.",
                     "For select models, see the compatibility tab.", "Series 2281F, 22811 and 2281X.",
                     "Compatible with 86T30 and 86T31 series."):
            data = page(text=text)
            for base in ("2281", "86T3"):
                self.assertTrue(check(data, doc(base)), text)
        data = page(text="Series 2281F, 2281, 22811, 86T30, 86T3 and 86T31.")
        for listed in ("2281F", "2281", "22811", "86T30", "86T3", "86T31"):
            self.assertFalse(check(data, doc(listed)), listed)
        self.assertTrue(check(data, doc("2281X")))

    def test_exclusions_years_and_hyphenated_variants(self):
        for sentence in ("Incompatible with Series 86T3.", "Excludes models 86T3 and 2859.",
                         "Series 86T3–1.", "Series 86T3‑1.", "Series 86T3.1.", "82–86T3 series.",
                         "Series 86T3/1.", "Series 86T3 - 1.", "Series 86T3 PRO.", "Series 86T3 (Plus only)."):
            self.assertTrue(check(page(text=sentence), doc("86T3")), sentence)
        paired = page(text="Series 86T3/86T30 and 1234 / 1234F.")
        self.assertEqual(series_lists.series(paired, "1616277"), {"86T3", "86T30", "1234", "1234F"})
        for sentence in ("Fits select models, 2023 and later.", "Fits select models, 2023.",
                         "Fits series, 2023 or newer."):
            self.assertTrue(check(page(text=sentence), doc("2023")), sentence)

    def test_batteries_and_bags_need_the_part_and_machine_together(self):
        data = page(heading="Battery Pack for SmartClean Robot", text="<p>Fits series 1605, 2142, and 1974.</p>")
        self.assertFalse(check(data, doc("2142", category="battery")))
        self.assertTrue(check(data, doc("2142")))
        self.assertTrue(check(data, doc("2142A", category="battery")))
        self.assertTrue(check(data, doc("2142", category="battery"), source_type="retailer"))
        self.assertTrue(check(data, {**doc("2142", category="battery"), "brand": "hoover"}))
        for text in ("Not for Series 2142.", "Except series 2142.", "Series 21420.", "Select models only."):
            self.assertTrue(check(page(heading="Battery", text=text), doc("2142", category="battery")))
        self.assertTrue(check(page(heading="Battery", text="Select models.",
                                   more=(("1611111", "Series 2142"),)), doc("2142", category="battery")))
        self.assertTrue(check(page(heading="Battery", text="Select models.") + b"<nav>Series 2142</nav>",
                              doc("2142", category="battery")))
        for heading in ("Bag for Select Canister Vacuums", "Bags (5 pack) for Butler Revolution Canister Vacuum", "Dust Bags"):
            self.assertEqual(series_lists.kind(heading)[:2], ("consumables", "bag"))
        for heading in ("Battery for Select Robotic Vacuums", "Battery Pack for Select Cordless Canister Vacuums"):
            self.assertEqual(series_lists.kind(heading)[:2], ("parts", "battery"))
        for heading in ("Battery Charger for Stick Vacuums", "Battery Door", "Battery Cover", "Battery Tray", "Battery Powered Stick Vacuum",
                        "Bag for Tool Storage", "Battery for Charger",
                        "Bag for Hose and Attachments", "Bag for Accessory Kit", "Bag for Upright Vacuum Accessories",
                        "Bag for Vacuum Storage", "Bag for Carrying Canister Vacuum", "Tool Bag", "Bag Door", "Dust Bag Holder", "Mesh Storage Bag", "Bagged Vacuum"):
            self.assertIsNone(series_lists.kind(heading), heading)

    def test_contrasts_exceptions_and_orders_cannot_prove_fit(self):
        rejected = ("Fits all but series 2281", "All models other than series 2281",
                    "No longer fits series 2281", "Unlike series 2281, this belt is flat",
                    "Series 2281 cannot use this belt", "Series 2281 requires a different belt",
                    "If you have series 2281, order part 1612345",
                    "Please call (800) 555-0123 to order: 2281 series")
        for text in rejected:
            self.assertTrue(check(page(text=text)), text)
            self.assertEqual(series_lists.series(page(text=f"{text}. Fits series 2475."), "1616277"), {"2475"})
        self.assertFalse(check(page(text="Fits Series Models 1770, 2281, and 2089 only.")))

    def test_kind(self):
        for heading, want in ((HEADING, "brush_roll"), ("Belt for Select Upright Vacuums", "belt"), ("Pump Belt - COG - ProHeat 2X® Revolution®", "belt"), ("Standard Filterfor Select CrossWave®", "filter"),
                              ("Pre Motor Foam Filter for Cleanview Vacuums", "filter"), ("Clean Tank with Cap for SpotClean Carpet Cleaners", "solution_tank"), ("Collection Tank - Little Green", "recovery_tank"),
                              ("Soft Mop Pads for Select SpinWave® Spin Mops", "mop_pad")):
            self.assertEqual(series_lists.kind(heading)[1], want, heading)
        for heading in ("Filter Door for CleanView", "Clean Tank Cap for SpotClean", "Brush Roll End Cap", "Belt Cover", "Hose Handle for Filter", "Filter and Belt Kit", "CrossWave Cleaning Formula"):
            self.assertIsNone(series_lists.kind(heading), heading)


if __name__ == "__main__":
    unittest.main()
