"""Check that a support list only proves the models printed on its cards, and only a type nothing on the card contradicts."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dom_lint
import model_lists as M
import verify_quotes as V

ZU = ("Shark Navigator Lift-Away Speed Upright Vacuum", "ZU560", "ZU560, ZU561, ZU562C,ZU563Show less")
OTHER = ("Shark Rotator", "NV500", "NV500, NV501")


def html(heading="Upright Vacuums", cards=(OTHER, ZU), shown=None, total=None, hide=""):
    tiles = "".join(f"<li><p>{a}</p><p>{b}</p><p>{c}</p></li>" for a, b, c in cards)
    n = len(cards)
    return (f"<main><div>Support</div><h1>{heading} Support</h1><p>Select your model</p><p>Showing {shown or n} of {total or n}</p>"
            f"<p>How to find your model number</p><ul{hide}>{tiles}</ul></main>").encode()


def page(model="ZU561", typ="upright"):
    return {"kind": "model", "brand": "shark", "type": typ, "model_number": {"v": model}}


def check(data, doc=None, field="type_basis", v=None, n=None, quote=None, kind="oem_web", loc=None):
    lines, rows = V.extract_lines(data), dom_lint.index_document(data)[0]
    doc = doc or page()
    number = doc["model_number"]["v"]
    n = n or next((i for i, line in enumerate(lines, 1) if i >= 8 and (i - 8) % 3 == 0 and number.casefold() in {c.casefold() for c in M.codes(line) or ()}), 11)
    v = v or (number if field == "model_number" else "Upright Vacuums")
    claim = {"v": v, "src": "shark-support-list-x", "loc": loc or f"list line {n}", "quote": quote or lines[n - 1]}
    return M.problems(field, claim, doc, data, lines, rows, kind)


class ModelListTests(unittest.TestCase):
    def test_listed_models(self):
        for model in ("ZU560", "ZU561", "ZU562C", "ZU563", "NV501"):
            self.assertEqual(check(html(), page(model)), [], model)
            self.assertEqual(check(html(), page(model), "model_number"), [], model)

    def test_near_misses(self):
        for model in ("ZU56", "ZU562", "ZU5601", "U560", "ZU563S"):
            self.assertIn("does not list this model", check(html(), page(model), n=11)[0], model)

    def test_only_a_whole_list(self):
        self.assertIn("not a whole support list", check(html(shown=1, total=2))[0])
        self.assertIn("not a whole support list", check(html(shown=9, total=9))[0])
        self.assertIn("not a whole support list", check(html("Most viewed help"))[0])
        self.assertIn("not a whole support list", check(html(), kind="retailer")[0])

    def test_only_the_number_line(self):
        for n in (9, 10, 14):
            self.assertTrue(check(html(), n=n if n < 12 else 5), n)
        self.assertIn("number line does not match", check(html(), quote="ZU560, ZU561")[0])
        self.assertIn("can only back", check(html(), field="specs.weight_lb")[0])
        self.assertIn("can only back", check(html(), loc="line 11")[0])

    def test_type_must_be_the_page_type(self):
        self.assertIn("proves the type upright", check(html(), page(typ="stick"))[0])
        self.assertIn("word for the type", check(html(), v="Upright")[0])

    def test_card_that_names_another_machine(self):
        for name in ("1200W Bagless Stick Vac", "Shark Vac-Then-Steam", "Shark Rocket Powerhead Vacuum"):
            card = (name, "ZU560", "ZU560, ZU561")
            self.assertIn("does not settle", check(html(cards=(card,)))[0], name)
            self.assertEqual(check(html(cards=(card,)), field="model_number"), [], name)

    def test_steam_mops(self):
        doc = page("S3501", "steam_mop")
        for name, good in (("Shark Steam Pocket Mop", True), ("S3501 / S3601 Series", True), ("Shark Pro Spray Mop", False), ("Shark Sonic Duo Carpet Cleaner", False)):
            got = check(html("Steam Mops", ((name, "S3501", "S3501, S3601"),)), doc, v="Steam Mops")
            self.assertEqual(got == [], good, name)

    def test_corded_and_cordless_need_the_product_name(self):
        for name, typ, word in (("Shark Rocket Corded Stick Vacuum with Self-Cleaning Brushroll", "stick", "Stick"), ("Shark Cordless Pro Vacuum", None, None),
                                ("Shark Replacement Brushroll for Stick Vacuum", None, None)):
            data = html("Corded Vacuums", ((name, "ZU560", "ZU560, ZU561"),))
            got = check(data, page(typ=typ or "stick"), v=word or "Stick")
            self.assertEqual(got == [], typ is not None, name)
        self.assertTrue(check(html("Corded Vacuums"), v="Corded Vacuums"))

    def test_hidden_list(self):
        self.assertTrue(check(html(hide=' style="display:none"')))

    def test_long_number_line_cannot_be_quoted(self):
        for count, good in ((40, True), (41, False)):
            line = ", ".join(["ZU561"] + [f"Z{i}" for i in range(10, 10 + count - 1)])
            self.assertEqual(check(html(cards=(("Shark Rotator", "ZU561", line),))) == [], good, count)
        line = ", ".join(["ZU561"] + [f"RV2820ZE{i}" for i in range(10, 38)])
        self.assertGreater(len(line), 300)
        self.assertIn("too long", check(html(cards=(("Shark Rotator", "ZU561", line),)))[0])

    def test_prose_is_no_number_line(self):
        for line in ("All ZU560 models", "Read Article", "see ZU560"):
            self.assertIsNone(M.codes(line), line)


if __name__ == "__main__":
    unittest.main()
