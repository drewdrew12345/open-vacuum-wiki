"""Check that a "What's in the box?" list only supports the exact model of its own page, item by item."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import box_list as B
import dom_lint
import verify_quotes as V

OWN, OTHERS = ["4329F"], ["4072L", "4184", "3836"]


def html(number="Model No. 4329F", heading="<h2>What's in the box?</h2>", items=None, between="", title="CrossWave Edge", hide="display:none"):
    items = items or ["FreshStart™ Antimicrobial Filter 1640898", "8 oz. PET PRO OXY Formula", "Dry Vacuum Tool 4184", "Crevice Tool 1611504"]
    return (f"<html><head><title>{title}</title></head><body><h1>{title}</h1><p>{number}</p>{between}{heading}<div style=\"{hide}\">"
            + "".join(f"<h3><span>{i}</span></h3>" for i in items) + "</div><h2>Already using one?</h2><p>Hose 1606420</p></body></html>").encode()


def check(data, quote, field="consumables[0].part_number", v=None, kind="oem_web", source="bissell-pp-4329f", box="What's in the box?", model=None):
    lines = V.extract_lines(data)
    where = f"line {lines.index(quote) + 1}, box line {lines.index(box) + 1}, model line {lines.index(model or 'Model No. 4329F') + 1}"
    claim = {"v": v or quote.split()[-1], "src": source, "loc": where, "quote": quote}
    return B.problems(field, claim, data, lines, dom_lint.index_document(data)[0], OWN, OTHERS, [], source, kind, "bissell")


FILTER = "FreshStart™ Antimicrobial Filter 1640898"


class BoxListTests(unittest.TestCase):
    def test_item_in_the_folded_or_open_list(self):
        for hide in ("display:none", ""):
            self.assertEqual(check(html(hide=hide), FILTER), [])
            self.assertEqual(check(html(hide=hide), "Crevice Tool 1611504", "attachments[0].part_number"), [])
            self.assertEqual(check(html(hide=hide), "Crevice Tool 1611504", "attachments[0].ref"), [])
        self.assertEqual(check(html(number="4329F"), FILTER, model="4329F"), [])

    def test_number_and_field(self):
        self.assertIn("claim records 1640899", check(html(), FILTER, v="1640899")[0])
        self.assertIn("no order number", check(html(), "8 oz. PET PRO OXY Formula", v="8")[0])
        self.assertIn("another vacuum's model", check(html(), "Dry Vacuum Tool 4184")[0])
        self.assertIn("can only support", check(html(), FILTER, "specs.weight_lb")[0])
        self.assertIn("can only support", check(html(), FILTER, "consumables[0].replacement_name")[0])

    def test_source_must_be_the_maker(self):
        self.assertIn("maker's own", check(html(), FILTER, kind="retailer_listing")[0])
        self.assertIn("maker's own", check(html(), FILTER, source="shark-pp-4329f")[0])

    def test_model_line(self):
        self.assertIn("own visible number line", check(html(number="Model No. 4072L"), FILTER, model="Model No. 4072L")[0])
        hidden = html(between="<p hidden>4329F</p>")
        self.assertIn("own visible number line", check(hidden, FILTER, model="4329F")[0])
        self.assertIn("another model number line", check(html(between="<p>Model No. 3836</p>"), FILTER)[0])
        self.assertIn("title names another", check(html(title="CleanView 3836"), FILTER)[0])

    def test_only_items_under_the_heading(self):
        self.assertIn("something other", check(html(), "Hose 1606420", "attachments[0].ref")[0])
        self.assertIn("something other", check(html(items=["Works with every BISSELL machine.", FILTER]), FILTER)[0])
        self.assertIn("visible", check(html(heading="<h2>Accessories</h2>"), FILTER, box="Accessories")[0])
        self.assertIn("visible", check(html(heading="<h2 hidden>What's in the box?</h2>"), FILTER)[0])

    def test_find_and_insert(self):
        data = html(); lines = V.extract_lines(data)
        got = B.find(data, lines, dom_lint.index_document(data)[0], OWN, OTHERS, [])
        self.assertEqual([g[3:] for g in got], [("FreshStart™ Antimicrobial Filter", "1640898"), ("Crevice Tool", "1611504")])
        text = "id: bissell-4329f\nconsumables: []\nsources:\n- a\nstatus: stub\n"
        section, record = B.entry("Filter", {"v": "1", "src": "b", "loc": "l", "quote": "Filter 1"})
        new = B.insert(text, "b", {section: [record]})
        self.assertEqual(new, "id: bissell-4329f\nconsumables:\n- kind: filter\n  name: Filter\n  part_number:\n    v: '1'\n    src: b\n    loc: l\n    quote: Filter 1\nsources:\n- b\n- a\nstatus: stub\n")

    def test_kinds(self):
        for name, section in (("Standard Filter", "consumables"), ("Mop Pads FlexClean Robot", "consumables"), ("ZeroGap™ Multi-Surface Brush Roll", "parts"),
                              ("3\" Tough Stain Brush", "attachments"), ("Accessory Bag", "attachments")):
            self.assertEqual(B.entry(name, {"src": "s", "loc": "l", "quote": "q"})[0], section, name)


if __name__ == "__main__":
    unittest.main()
