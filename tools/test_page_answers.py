"""Check that an answer on a product page supports care steps and selected measures for the exact model of that page."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dom_lint
import page_answers as P
import verify_quotes as V

OWN, OTHERS = ["HV292"], ["HV301", "NV350"]
URL = "https://www.example.com/products/122/shark-rocket-handheld-vacuum/"
Q1, Q2 = "How often should I wash the filters?", "How do I empty the cup?"
A1 = "Wash the pre-motor filters every month. Let them air-dry completely. Foam may look stained."
A2 = "Wash the post-motor filter once a year."
FORM = "<p>Was this information helpful?</p><p>Yes</p><p>No</p>"


def html(title="Shark Rocket Handheld Vacuum (HV292) | Shark", first=A1, question=Q1, between="", wrap="faq", body=""):
    return (f"<html><head><title>{title}</title></head><body><h1>Shark Rocket Handheld Vacuum</h1>{body}<div class='{wrap}'><h3>Filters</h3>"
            f"<p>{question}</p>{between}<div style='display:none'><p>{first}</p><p>{A2}</p>{FORM}</div>"
            f"<p>{Q2}</p><div style='display:none'><p>Press the release button.</p>{FORM}</div></div>"
            "<div class='reviews' data-bv-show='reviews'><p>I wash mine every week.</p></div></body></html>").encode()


def check(data, quote=A1, question=Q1, line=None, field="maintenance[0].refs[0]", kind="oem_web", url=URL, own=OWN, doc_kind="model",
          name="Shark Rocket Handheld Vacuum HV292", products=("Rocket Ultra-Light", "ION Robot 750", "Clean It")):
    lines = V.extract_lines(data)
    where = f"line {lines.index(line or quote) + 1}, answer to line {lines.index(question) + 1}"
    return P.problems(field, {"src": "shark-hv292-page", "loc": where, "quote": quote}, {"kind": doc_kind, "brand": "shark", "name": name}, data, lines,
                      dom_lint.index_document(data)[0], own, OTHERS, [], kind, url, products)


class PageAnswerTests(unittest.TestCase):
    def test_answer_lines(self):
        self.assertEqual(check(html()), [])
        self.assertEqual(check(html(), A2), [])
        self.assertIn("in a hidden element", dom_lint.dom_violation(html(), A1))

    def test_only_care_steps(self):
        for field in ("model_number", "type_basis", "specs.weight_lb", "consumables[0].part_number", "issues[0].refs[0]", "maintenance[0].parts_needed[0]"):
            self.assertIn("only support a care step", check(html(), field=field)[0])
        self.assertIn("only support a care step", check(html(), doc_kind="family")[0])

    def test_whole_sentences(self):
        for quote in ("Wash the pre-motor filters every month.", "Let them air-dry completely.",
                      "Wash the pre-motor filters every month. Let them air-dry completely."):
            self.assertEqual(check(html(), quote, line=A1), [], quote)
        for quote in ("Wash the pre-motor filters every month", "the pre-motor filters every month.", "Wash the pre-motor filters every week.",
                      "Wash the pre-motor filters every month. Foam may look stained.", "Let them", ""):
            self.assertIn("does not match", check(html(), quote, line=A1)[0], quote)

    def test_the_page_must_be_the_models_own(self):
        self.assertIn("exact model number", check(html(title="Shark Rocket Handheld Vacuum"))[0])
        self.assertIn("exact model number", check(html(title="Shark Rocket HV292UK Vacuum"))[0])
        self.assertIn("another model", check(html(title="Shark Rocket (HV292) and (HV301)"))[0])
        self.assertIn("part or accessory", check(html(title="Shark HV292 Replacement Filter"))[0])
        self.assertIn("maker's own", check(html(), kind="retailer_listing")[0])

    def test_address_with_the_number(self):
        plain = html(title="Shark Rocket", body="<p>Item # HV292</p>")
        self.assertEqual(check(plain, url="https://www.example.com/en_US/rocket/HV292.html"), [])
        self.assertIn("exact model number", check(plain)[0])
        self.assertIn("exact model number", check(plain, url="https://www.example.com/en_US/rocket/HV301.html")[0])
        hidden = html(title="Shark Rocket", body="<p hidden>Item # HV292</p>")
        self.assertIn("exact model number", check(hidden, url="https://www.example.com/en_US/rocket/HV292.html")[0])

    def test_question_and_answer_belong_together(self):
        self.assertIn("something other", check(html(), "Press the release button.")[0])
        self.assertIn("not a question", check(html(question="Filters and care"), question="Filters and care")[0])
        self.assertIn("something other", check(html(wrap="panel"))[0])
        self.assertIn("something other", check(html(between="<h3>Related</h3>"))[0])
        self.assertIn("something other", check(html(), "Yes")[0])
        self.assertIn("something other", check(html(), "I wash mine every week.", question=Q2)[0])

    def test_other_models(self):
        self.assertIn("names another model", check(html(first="On the HV301, wash it every month."), "On the HV301, wash it every month.")[0])
        q = "How often should I wash the NV350 filters?"
        self.assertIn("names another model", check(html(question=q), question=q)[0])

    def test_questions_copied_from_another_product(self):
        about = lambda text: html(first=A1 + " " + text)
        self.assertIn("another product, ION Robot 750", check(about("The ION™ Robot 750 runs for an hour."), "Let them air-dry completely.", line=A1 + " The ION™ Robot 750 runs for an hour.")[0])
        text = "The IonForce Pet runs for an hour."  # our page spells it "Ionforce Pet"
        self.assertIn("another product, Ionforce Pet", check(about(text), "Let them air-dry completely.", line=A1 + " " + text, products=("Ionforce Pet",))[0])
        both = "The Rocket HV292 is lighter than the ION Robot 750."  # a comparison on this product's own page
        self.assertEqual(check(about(both), "Let them air-dry completely.", line=A1 + " " + both), [])
        plain = "To clean it, use a cloth."  # "Clean It" is a product name; these are ordinary words
        self.assertEqual(check(about(plain), "Let them air-dry completely.", line=A1 + " " + plain), [])

    def test_product_names(self):
        self.assertEqual(P.product_name("BISSELL CleanView® Max Allergen Upright Vacuum 4200", "bissell", ["4200"]), "CleanView Max Allergen")
        self.assertEqual(P.product_name("Shark HV292", "shark", ["HV292"]), "")
        self.assertTrue("cleanview max allergen" in {name.casefold() for name in P.brand_products("bissell")})

    def test_find(self):
        data = html(); lines = V.extract_lines(data)
        got = P.find(data, lines, dom_lint.index_document(data)[0], URL, OWN, OTHERS, [], {"brand": "shark", "name": "Shark Rocket Handheld Vacuum HV292"}, ())
        self.assertEqual([lines[n - 1] for n, _m in got], [A1, A2, "Press the release button."])

class SharkSpecTests(unittest.TestCase):
    cord = "What is the total cord length?"
    feet = "The power cord is 30 feet long."

    def check(self, q=cord, a=feet, field="cord_length_ft", v="30", unit="ft", note="", kind="upright",
              title="Shark Rocket HV292", more="", before="", extra="", source="oem_web", brand="shark", quote=None, url=URL):
        body = f"<p>HV292</p><div class='faq'><p>{q}</p><div style='display:none'>{before}<p>{a}</p>{extra}{FORM}</div>{more}</div>"
        data = f"<html><head><title>{title}</title></head><body>{body}</body></html>".encode()
        lines = V.extract_lines(data)
        loc = f"line {lines.index(a) + 1}, answer to line {lines.index(q) + 1}"
        claim = dict(v=v, unit=unit, note=note, quote=quote or a, loc=loc)
        doc = dict(kind="model", brand=brand, type=kind, name="Shark Rocket", model_number=dict(v="HV292"))
        return P.problems("specs." + field, claim, doc, data, lines, dom_lint.index_document(data)[0],
                          OWN, OTHERS, [], source, url, ("Rocket Ultra-Light",))

    def test_exact_field_and_whole_answer(self):
        self.assertEqual(self.check(), [])
        for bad in (dict(q="What is the cord length?"), dict(field="weight_lb"), dict(unit="m"), dict(v="3"),
                    dict(a="25-30 feet"), dict(a="25 feet or 30 feet."), dict(a="The charging base cord is 30 feet long."),
                    dict(extra="<p>Only for one version.</p>"), dict(before="<p>Depends on version.</p>"),
                    dict(more=f"<p>{self.cord}</p><p>25 feet</p>")):
            self.assertTrue(self.check(**bad), bad)

    def test_other_machine(self):
        for title in ("Shark HV292 and NV350", "Replacement filters for Shark HV292"):
            self.assertTrue(self.check(title=title, url=URL + "HV292.html"))
        self.assertTrue(self.check(more='<p>fireFAQgaEvent( "NV350", "", "1", "");</p>'))
        for bad in (dict(title="Shark HV292UK"), dict(brand="other"), dict(source="retailer_listing"),
                    dict(more="<p>For the Rocket Ultra-Light</p>"),
                    dict(more="<p>fireFAQgaEvent('NV350', '', '1', '');</p>")):
            self.assertTrue(self.check(**bad), bad)

    def test_full_machine(self):
        q = "What is the weight of the vacuum?"
        a = "The full unit weighs only 12.5 lbs. The canister alone is 7.5 lbs."
        args = dict(q=q, a=a, field="weight_lb", v="12.5", unit="lb", note="Full unit.")
        self.assertEqual(self.check(**args), [])
        self.assertTrue(self.check(**{**args, "a": "The full upright weighs only 12.5 lbs.", "kind": "handheld"}))
        for bad in (dict(v="7.5"), dict(note=""), dict(quote=a.split(" The")[0]), dict(a="The canister weighs 12.5 lbs.")):
            self.assertTrue(self.check(**{**args, **bad}))
        self.assertEqual(self.check("What are the dimensions of the vacuum?", '45" high x 10" wide x 12" deep',
                                    "dimensions", '45" high x 10" wide x 12" deep', ""), [])

    def test_cup_and_robot(self):
        q = "What is maximum dirt capacity of the dust cup container?"
        args = dict(q=q, a="The dust cup holds 3.3 dry quarts.", field="dust_cup_capacity", v="3.3", unit="dry qt")
        self.assertEqual(self.check(**args), [])
        self.assertTrue(self.check(**args, more="<p>What is the maximum dirt capacity for the dust cup container?</p>"))
        args = dict(q="How long does my robot take to charge?", a="Your Shark ION™ Robot needs about 3 hours to fully charge.",
                    field="charge_time_h", v="3", unit="h", note="Approximate time to fully charge the robot.", kind="robot")
        self.assertEqual(self.check(**args), [])
        for subject in ("battery", "base station"):
            self.assertTrue(self.check(**{**args, "a": args["a"].replace("Robot", subject)}))

    def test_runtime_requires_setting(self):
        args = dict(q="How long should my battery charge last?", a="A full charge can last up to 24 minutes on the bare floor setting.",
                    field="runtime_min", v="24", unit="min", note="Up to this time on the bare floor setting.")
        self.assertEqual(self.check(**args), [])
        for bad in (dict(note=""), dict(a="A full charge can last up to 24 minutes."), dict(note="Up to this time on the carpet setting.")):
            self.assertTrue(self.check(**{**args, **bad}))


if __name__ == "__main__":
    unittest.main()
