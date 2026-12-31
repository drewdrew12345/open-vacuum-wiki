"""Check that a part's own page only supports the vacuums its fit list names, number by number."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dom_lint
import part_pages as P
import verify_quotes as V

CODES = "CU500, NV350E, NV351, NV352, NV350_26, nv356E"


def html(heading="Foam &amp; Felt Filter Kit", number="XFF350", codes=CODES, intro="Replacement filters for your vacuum.", again=None, lead="Compatible with: <br><br>", hide="", extra=""):
    return (f"<div><h1>{heading}</h1><div><span>Model:</span> <span>{number}</span></div><p>{intro}</p><h2>Product Details</h2>"
            f"<div{hide}><span>{lead} {codes}</span><div><span>Model:</span> <span>{again or number}</span></div></div>{extra}</div>").encode()


def page(model="NV352", group="consumables", what="filter", tier=None):
    entry = {"kind": what} if group == "consumables" else {"category": what}
    return {"brand": "shark", "tier": tier, "model_number": {"v": model}, group: [entry]}


def check(data, doc=None, v="XFF350", group="consumables", field=None, kind="oem_web", source="shark-part-xff350", m=None, others=(), quote=None):
    lines, rows = V.extract_lines(data), dom_lint.index_document(data)[0]
    n = next(i for i, line in enumerate(lines, 1) if line.startswith("Model:"))
    m = m or next((i for i in range(n + 1, len(lines) + 1) if P.fit_codes(lines, i)), len(lines))
    claim = {"v": v, "src": source, "loc": f"line {n}, fit list line {m}", "quote": quote or lines[n - 1]}
    return P.problems(field or f"{group}[0].part_number", claim, doc or page(group=group), data, lines, rows, list(others), source, kind)


class PartPageTests(unittest.TestCase):
    def test_named_models(self):
        for model in ("NV352", "CU500", "NV350E", "nv352", "NV356E"):
            self.assertEqual(check(html(), page(model)), [], model)
        self.assertEqual(check(html(lead="Compatible with:")), [])
        self.assertEqual(check(html(codes="AZ4000,NV352;UV5000. IW4624")), [])

    def test_near_misses_are_not_named(self):
        for model in ("NV350", "NV35", "NV3520", "V352", "NV352C", "NV356", "350E"):
            self.assertIn("does not name this model", check(html(), page(model))[0], model)

    def test_covered_number_counts_but_an_alias_does_not(self):
        doc = page("NV999")
        self.assertIn("does not name", check(html(), {**doc, "aliases": [{"v": "NV352"}]})[0])
        self.assertEqual(check(html(), {**doc, "covered_model_numbers": [{"v": "NV352"}]}), [])

    def test_pages_that_ask_to_check_first(self):
        for intro in ("Please check the date code listed on the prongs of the power cord plug.", "IMPORTANT: Please check your handheld vacuum to confirm compatibility.",
                      "If your current battery reads XBATR640US, your unit is compatible."):
            self.assertIn("check something", check(html(intro=intro))[0], intro)
        self.assertTrue(check(html(codes="NV352, NV351 (please remove the battery pack and check the voltage)"), m=5))

    def test_list_must_be_plain_numbers(self):
        for codes in ("most NV models", "NV352 and similar", "all except NV352", "IP1000 series", ""):
            lines = V.extract_lines(html(codes=codes))
            self.assertFalse(any(P.fit_codes(lines, i) for i in range(1, len(lines) + 1)), codes)
        self.assertTrue(check(html(lead="Not compatible with:")))
        self.assertTrue(check(html(lead="Customers also bought:")))

    def test_heading_names_the_kind_of_part(self):
        for heading in ("Filter Cover", "Brushroll Door", "Dust Cup", "Pre-Motor Filter Holder", "HEPA Filter Frame", "Motorized Floor Nozzle", "Pet Multi-Tool", "Shark Navigator Vacuum"):
            self.assertIsNone(P.kind(heading), heading)
            self.assertIn("does not name a part", check(html(heading=heading))[0], heading)
        for heading, want in {"\u200bShark® Robot Li-ion Battery\u200b": ("parts", "battery"), "Soft Roller": ("parts", "brush_roll"), "PowerFins® Brushroll": ("parts", "brush_roll"),
                              "Shark® Self-Empty Base Pre-Motor Filter Kit": ("consumables", "filter"), "Matrix Antimicrobial Mop Pads": ("consumables", "mop_pad"),
                              "Shark® VACMOP™ Disposable Pads 10 ct": ("consumables", "mop_pad"), "Triple Side Brushes (2)": ("parts", "other")}.items():
            self.assertEqual(P.kind(heading), want, heading)
        self.assertIn("another kind of part", check(html(heading="HEPA Filter"), page(what="belt"))[0])
        self.assertIn("another kind of part", check(html(), page(group="parts", what="battery"), field="parts[0].part_number")[0])

    def test_number_and_quote(self):
        self.assertEqual(check(html(number="XSKBRUSHRO", heading="Brushroll"), page(group="parts", what="brush_roll"), v="XSKBRUSHRO", group="parts"), [])
        self.assertIn("claim records XFF351", check(html(), v="XFF351")[0])
        self.assertIn("stored quote", check(html(), quote="Model: XFF35")[0])
        self.assertIn("exactly one part number", check(html(again="XFF360"))[0])
        self.assertIn("another vacuum", check(html(), others=["XFF350"])[0])

    def test_source_field_and_visibility(self):
        self.assertIn("maker's own page", check(html(), kind="retailer_listing")[0])
        self.assertIn("maker's own page", check(html(), source="lowes-part-xff350")[0])
        for field in ("specs.weight", "attachments[0].part_number", "consumables[0].replacement_name"):
            self.assertIn("only support", check(html(), field=field)[0])
        self.assertTrue(check(html(hide=' style="display:none"')))
        self.assertTrue(check(html(extra="<h1>HEPA Filter</h1>")))
        self.assertIn("do not fit", check(html(), m=99)[0])

    def test_find_and_missing(self):
        data = html()
        pages = {"shark-part-xff350": (data, V.extract_lines(data), dom_lint.index_document(data)[0])}
        bare = {"brand": "shark", "model_number": {"v": "NV352"}}
        found = P.find(bare, pages, [])
        self.assertEqual([(g, e["kind"], e["part_number"]["v"]) for g, e in found], [("consumables", "filter", "XFF350")])
        self.assertEqual(P.missing(bare, found), found)
        self.assertEqual(P.missing({**bare, "attachments": [{"name": "Filter kit XFF350"}]}, found), [])
        self.assertEqual(P.missing({**bare, "consumables": [{"kind": "filter", "part_number": {"v": "XHF350"}}]}, found), [])
        self.assertEqual(P.find({**bare, "model_number": {"v": "NV350"}}, pages, []), [])


if __name__ == "__main__":
    unittest.main()
