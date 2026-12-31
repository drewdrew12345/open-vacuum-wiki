"""Check that a spec cited from a maker page's product data matches this model's own row."""
import json, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import product_data as P
import verify_quotes as V

ROWS = {
    "SUMMARY": [("Cord Length", "21 ft."), ("Amps", "12")],
    "SPECIFICATIONS": [("Charging time", "3.5Hr"), ("Noise", "65dB Normal / 70dB Turbo"), ("Battery Type", "Lithium-ion"),
                       ("Battery Life", "Up to 120 minutes*. *In normal mode using two batteries"), ("Replacement Filter", "VEF-SP02R")],
    "DIMENSIONS/WEIGHTS": [("Net Weight (w/o accys)", "5.95 lbs"), ("Shipping Weight (pkg)", "18 lbs"), ("Product (W x H x D)", '10.2" x 44.1" x 10.6"')],
    "TWICE": [("Voltage", "25.2V"), ("Voltage", "18V")],
}


def saved(sku="A900BM", title="LG CordZero A9 Cordless Stick Vacuum (A900BM) | LG USA", scripts=1):
    held = {"props": {"pageProps": {"productData": {"product": {"sku": sku}, "allInfo": [
        {"subtitle": group, "tableData": [{"term": t, "description": d} for t, d in rows]} for group, rows in ROWS.items()]}}}}
    script = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(held)}</script>'
    return f"<html><head><title>{title}</title></head><body><p>A900BM</p>{script * scripts}</body></html>".encode()


def reasons(field, v, unit, row, quote=None, data=None, source="lg-auto-a900bm", kind="mfr_product_page_auto", typ="stick", **more):
    group, term = row.split(": ", 1)
    claim = {"v": v, "unit": unit, "src": source, "loc": f"product data, {row}", "quote": quote or dict(ROWS.get(group, [])).get(term, ""), **more}
    doc = {"id": "lg-a900bm", "kind": "model", "brand": "lg", "type": typ, "model_number": {"v": "A900BM"}}
    return P.problems(field, claim, doc, data or saved(), ["A900BM"], {"A905RM"}, V.brand_code_patterns(["A900BM", "A905RM"]), source, kind)


class ProductData(unittest.TestCase):
    def good(self, *args, **kw):
        self.assertEqual(reasons(*args, **kw), [], args)

    def bad(self, why, *args, **kw):
        got = reasons(*args, **kw)
        self.assertTrue(got and why in got[0], (args, got))

    def test_rows_that_prove_a_spec(self):
        self.good("specs.charge_time_h", "3.5", "h", "SPECIFICATIONS: Charging time")
        self.good("specs.weight_lb", "5.95", "lb", "DIMENSIONS/WEIGHTS: Net Weight (w/o accys)")
        self.good("specs.motor_current_a", "12", "A", "SUMMARY: Amps")
        self.good("specs.dimensions", '10.2" x 44.1" x 10.6"', None, "DIMENSIONS/WEIGHTS: Product (W x H x D)")
        self.good("consumables[0].part_number", "VEF-SP02R", None, "SPECIFICATIONS: Replacement Filter")

    def test_wrong_value_unit_field_or_quote(self):
        self.bad("prints 3.5 h", "specs.charge_time_h", "4", "h", "SPECIFICATIONS: Charging time")
        self.bad("prints 5.95 lb", "specs.weight_lb", "5.95", "kg", "DIMENSIONS/WEIGHTS: Net Weight (w/o accys)")
        self.bad("does not print weight_lb", "specs.weight_lb", "18", "lb", "DIMENSIONS/WEIGHTS: Shipping Weight (pkg)")
        self.bad("does not print runtime_min", "specs.runtime_min", "3.5", "h", "SPECIFICATIONS: Charging time")
        self.bad("whole product data description", "specs.charge_time_h", "3.5", "h", "SPECIFICATIONS: Charging time", quote="3.5")
        self.bad("only support a spec", "type_basis", "Lithium-ion", None, "SPECIFICATIONS: Battery Type")
        self.bad("not this part's number", "consumables[0].part_number", "Lithium-ion", None, "SPECIFICATIONS: Battery Type")

    def test_a_condition_needs_a_note(self):
        for field, v, unit, row in (("specs.runtime_min", "120", "min", "SPECIFICATIONS: Battery Life"), ("specs.sound_dba", "65", "dB", "SPECIFICATIONS: Noise")):
            self.bad("say so in a note", field, v, unit, row)
            self.good(field, v, unit, row, note="with two batteries")

    def test_row_must_exist_once(self):
        self.bad("no such", "specs.voltage_v", "25.2", "V", "SPECIFICATIONS: Voltage", quote="25.2V")
        self.bad("more than once", "specs.voltage_v", "25.2", "V", "TWICE: Voltage", quote="25.2V")

    def test_page_must_be_this_models_own(self):
        row = ("specs.charge_time_h", "3.5", "h", "SPECIFICATIONS: Charging time")
        self.bad("another model", *row, data=saved(sku="A905RM"))
        self.bad("title names another model", *row, data=saved(title="LG CordZero A9 (A905RM) | LG USA"))
        self.bad("holds no product data", *row, data=saved(scripts=2))
        self.bad("holds no product data", *row, data=b"<html><body>A900BM</body></html>")
        self.bad("maker's own product page", *row, kind="retailer_listing")
        self.bad("maker's own product page", *row, source="shop-a900bm")

    def test_the_quote_checker_uses_it(self):
        doc = {"id": "lg-a900bm", "kind": "model", "tier": "B", "brand": "lg", "type": "stick", "model_number": {"v": "A900BM"}, "specs": {
            "charge_time_h": {"v": "4", "unit": "h", "src": "lg-auto-a900bm", "loc": "product data, SPECIFICATIONS: Charging time", "quote": "3.5Hr"}}}
        import hashlib
        data = saved()
        sha, out = hashlib.sha256(data).hexdigest(), []
        V.check_page(doc, {"lg-auto-a900bm": {"sha256": sha, "source_type": "mfr_product_page_auto"}}, {sha: data}, out)
        self.assertIn(("lg-a900bm", "specs.charge_time_h", "the product data row prints 3.5 h, the claim records 4 h"), out)


if __name__ == "__main__":
    unittest.main()
