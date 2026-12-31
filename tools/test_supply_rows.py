"""Archived model pages with numbered filters or pads in their own spec table."""
from copy import deepcopy
import unittest

import supply_rows as sr
import verify_quotes as vq


KEY = "blackanddecker-test"
DOC = dict(kind="model", type="handheld", brand="blackanddecker", model_number={"v": "HNVC115J06"}, sources=[KEY])
SRC = dict(source_type="oem_web", url="https://web.archive.org/web/20210422111629id_/https://www.blackanddecker.com/products/vacs/hnvc115j06")
BOX = "(1) HNVC115J06 hand vacuum (1) Washable Filter (HNVCF10)"


def page(model="HNVC115J06", content=BOX, before="", replacement="", wrap="{}", more=""):
    repl = f"<tr><td>Replacement Filters</td><td>{replacement}</td></tr>" if replacement else ""
    block = (f"<div>Model No. {model}</div><h1>Vacuum</h1>{before}<h2>Product Specs</h2>"
             f"<table>{repl}<tr><td>Includes</td><td>{content}</td></tr>{more}</table><h2>Owner's Toolbox</h2>")
    return wrap.format(block).encode()


class Rows(unittest.TestCase):
    def numbers(self, doc=DOC, source=SRC, **kwargs):
        data = page(**kwargs)
        found = sr.find(doc, {KEY: source}, lambda _: data)
        return [item["part_number"]["v"] for _, item in found]

    def test_full_rows(self):
        data = page()
        pair, = sr.find(DOC, {KEY: SRC}, lambda _: data)
        group, item = pair
        self.assertEqual(group, "consumables")
        claim = item["part_number"]
        self.assertEqual(claim["quote"], vq.extract_lines(data)[3])
        self.assertEqual(claim["loc"], "supply row 4, model line 1")
        self.assertEqual(self.numbers(), ["HNVCF10"])
        field = "consumables[0].part_number"
        doc = dict(DOC, consumables=[item])
        self.assertIsNone(sr.problem(field, claim, doc, KEY, SRC, data))
        for changed in (dict(v="HNVCF1"), dict(quote="HNVCF10"), dict(loc="supply row 4, model line 2")):
            self.assertTrue(sr.problem(field, {**claim, **changed}, doc, KEY, SRC, data))
        self.assertTrue(sr.problem("parts[0].part_number", claim, doc, KEY, SRC, data))
        bad = deepcopy(doc)
        bad["consumables"][0]["kind"] = "belt"
        self.assertTrue(sr.problem(field, claim, bad, KEY, SRC, data))

    def test_filters_and_pads(self):
        self.assertEqual(self.numbers(content="(1) Dusting Brush (E0101) (1) Washable Foam Filter (E0106)"), ["E0106"])
        self.assertEqual(self.numbers(content="(1) VPF20 washable pleated filter (1) VPF10 Washable pre-filter",
                                      replacement="VBF10"), ["VBF10", "VPF20", "VPF10"])
        pads = "Steam mop 25 ft. cord 2 Washable microfiber pads (model SMP20) 1 Lift & Reach head pad (model SMP30)"
        self.assertEqual(self.numbers(content=pads), [])
        self.assertEqual(self.numbers(content=pads, doc=dict(DOC, type="steam_mop")), ["SMP20", "SMP30"])

    def test_identity(self):
        for model in ("HNVC115J0", "HNVC115J06A", "HNVC115J06 / HNVC115J07", "HNVC115 Series"):
            self.assertEqual(self.numbers(model=model), [])
        self.assertEqual(self.numbers(doc=dict(DOC, brand="other")), [])
        self.assertEqual(self.numbers(source=dict(SRC, source_type="retailer_listing")), [])
        for url in (SRC["url"] + "a", SRC["url"].replace("www.blackanddecker.com", "www.blackanddecker.com.example")):
            self.assertEqual(self.numbers(source=dict(SRC, url=url)), [])

    def test_scope(self):
        for row in ("(1) Washable Filter (HNVCF10) (1) HNVCF10 scented tablet", "Not " + BOX, BOX + " except HNVC115J06",
                    "(1) Battery (HNVCF10)", "(1) Hose nozzle filter (HNVCF10)", "(1) CUASF10 filter kit"):
            self.assertEqual(self.numbers(content=row), [], row)
        self.assertEqual(self.numbers(content=BOX.replace("HNVC115J06", "HNVC115J07"), replacement="VF200SP"), [])
        self.assertEqual(self.numbers(content="(1) HNVC115J07 (1) Washable Filter (HNVCF10)"), [])
        self.assertEqual(self.numbers(more="<tr><td>Fits</td><td>HNVC115J07</td></tr>"), [])
        self.assertEqual(self.numbers(before="<p>Model No. HNVC115J07</p>"), [])
        self.assertEqual(self.numbers(before="<h1>Other vacuum</h1>"), [])
        self.assertEqual(self.numbers(more="<tr><td>Includes</td><td>Another vacuum</td></tr>"), [])
        for wrap in ("<nav>{}</nav>", '<div class="related-products">{}</div>', "<div hidden>{}</div>"):
            self.assertEqual(self.numbers(wrap=wrap), [])


if __name__ == "__main__":
    unittest.main()
