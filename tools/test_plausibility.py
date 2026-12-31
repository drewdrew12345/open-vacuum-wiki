"""Check that impossible specs are flagged, ordinary ones are not, and marked values stay visible as doubtful."""
import copy, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "site"), str(ROOT / "tools")]
import plausibility as P
from build import Html


def claim(v, unit=None, quote=None, **kw):
    return {"v": v, "src": "x", "quote": quote or f"{v} {unit or ''}", "conf": "high", **({"unit": unit} if unit else {}), **kw}


def page(type_="upright", region="US", listed=None, name="Test", **specs):
    return {"id": "acme-1", "brand": "acme", "name": name, "type": type_, "region": region, "specs": specs, "listed_attributes": listed or []}


def rules(p):
    return {(f.field, f.rule) for f in P.check(p)}


class PlausibilityTests(unittest.TestCase):
    def test_numbers_keep_fractions_decimal_commas_and_thousands(self):
        for text, want in (("25,2", [25.2]), ("12,000", [12000]), ("10 1/2", [10.5]), ("1-1/4", [1.25]), ("¾", [.75]), ("220-240", [220, 240]), (".65", [.65])):
            self.assertEqual(P.number(text), want, text)

    def test_ordinary_machines_pass(self):
        self.assertEqual(rules(page(motor_power_w=claim(960, "W"), motor_current_a=claim(8, "A"), voltage_v=claim(120, "V"), weight_lb=claim(15, "lb"),
                                    weight_kg=claim("6,8", "kg"), cord_length_ft=claim(27, "ft"), hose_length_ft=claim(8, "ft"))), set())
        self.assertEqual(rules(page("stick", motor_power_w=claim(181, "W"), motor_current_a=claim("8.38", "A"), voltage_v=claim("21.6", "V"),
                                    charge_time_h=claim(240, "min"), runtime_min=claim("2 x 70", "min"))), set())
        self.assertEqual(rules(page("handheld", charge_time_h=claim(16, "h"), weight_lb=claim("1.2", "lb"))), set())

    def test_electrical_figures_must_agree(self):
        self.assertIn(("motor_power_w", "electrical"), rules(page(motor_power_w=claim(960, "W"), motor_current_a=claim("3.6", "A"))))
        self.assertIn(("motor_power_w", "electrical"), rules(page("stick", motor_power_w=claim(52, "W"), motor_current_a=claim(1, "A"), voltage_v=claim("21.6", "V"))))

    def test_mains_and_charger_voltages(self):
        self.assertIn(("voltage_v", "mains"), rules(page(voltage_v=claim(220, "V"))))
        self.assertNotIn(("voltage_v", "mains"), rules(page(region="AU", voltage_v=claim("220-240", "V"))))
        self.assertIn(("voltage_v", "charger"), rules(page("robot", None, voltage_v=claim("100–240", "V"))))

    def test_hose_copied_from_cord(self):
        self.assertIn(("hose_length_ft", "same-length"), rules(page(hose_length_ft=claim(30, "ft"), cord_length_ft=claim(30, "ft"))))
        self.assertEqual(rules(page(hose_length_ft=claim(6, "ft"), cord_length_ft=claim(6, "ft"))), set())

    def test_values_must_fit_the_machine_type(self):
        self.assertIn(("weight_lb", "type"), rules(page("handheld", weight_lb=claim("15.5", "lb"))))
        self.assertIn(("bin_capacity", "type"), rules(page("robot", bin_capacity=claim(4, "L"))))
        self.assertIn(("dirty_tank_capacity", "type"), rules(page(dirty_tank_capacity=claim(1, "L"))))

    def test_sizes_that_include_the_dock_or_the_box(self):
        for type_, value, unit, bad in (
                ("robot", "17.91 in L x 12.6 in W x 14.49 in H", None, True), ("robot", "13.8 × 13.8 × 3.8in", None, False),
                ("robot", "350 x 350 x 103.8mm", None, False), ("robot", "8.7 x 10.6 x 44.1", "in", True),
                ("stick", "11.89 in L x 7.87 in W x 29.65 in H", None, True), ("stick", "680x115x135", None, True),
                ("stick", "10 x 8.5 x 44.5 in", None, False), ("upright", '12.2"L x 10.63"W x 26.38"H', None, True),
                ("upright", "300 x 350 x 1150 mm (11.8 x 13.8 x 45.3 in)", None, False), ("handheld", "8 x 5 x 16 in", None, False),
                ("stick", "short", None, False), ("stick", "10 x 8 in", None, False)):
            self.assertEqual(("dimensions", "size") in rules(page(type_, dimensions=claim(value, unit))), bad, value)
        self.assertIn(("weight_lb", "type"), rules(page("robot", weight_lb=claim("15.43", "lb"))))
        self.assertNotIn(("weight_lb", "type"), rules(page("robot", weight_lb=claim("12.79", "lb"))))
        self.assertEqual(rules({**page("robot", weight_kg=claim("15.4", "kg"), dimensions=claim("578 × 578 × 300", "mm")), "brand": "karcher"}), set())

    def test_labels_units_and_selected_values(self):
        self.assertIn(("bag_capacity", "label"), rules(page(bag_capacity=claim("4 Gallons", None, "Canister Ash Capacity: 4 Gallons"))))
        self.assertIn(("weight_lb", "label"), rules(page(weight_lb=claim(18, "lb", "Package weight: 18 lb"))))
        self.assertNotIn(("cord_length_ft", "label"), rules(page(cord_length_ft=claim("19.69", "ft", "6m Cable / 8m Operation Radius"))))
        self.assertIn(("cleaning_width_in", "unit"), rules(page(cleaning_width_in=claim(12, "in", "Width 12 cm"))))
        self.assertIn(("runtime_min", "one-of"), rules(page("stick", runtime_min=claim(15, "min", "Run Time: 15/30/60min"))))
        self.assertIn(("weight_lb", "lb-kg"), rules(page(weight_lb=claim(15, "lb"), weight_kg=claim(15, "kg"))))

    def test_part_numbers_must_be_printed_in_their_own_quote(self):
        for value, quote, ok in (("HHVKF10", "Replacement Filter (Hhvkf10)", True), ("AVPF3", "Filter: AVPF-3", True), ("Type U", "Uses TYPE U bags", True), ("5430213", "cartridge filter SKU5430213", True),
                                 ("2032", "Part 12032", False), ("2032", "Part 2032A", False), ("AVPF3", "Filter: AVPF 30", False), ("AVPF3", "", False), ("--", "--", False)):
            p = {**page(), "consumables": [{"name": claim("Filter"), "part_number": claim(value, None, quote or " ")}]}
            self.assertEqual(rules(p), set() if ok else {("consumables[0].part_number", "part")}, (value, quote))
        p = {"id": "acme-2", "parts": [{"replacement_name": claim("HEPA Filter", None, "Foam filter")}]}
        self.assertEqual([(f.field, s) for f, s in P.evaluate([p], [])[0]], [("parts[0].replacement_name", "open")])

    def test_a_part_is_filed_as_what_its_name_says(self):
        def found(group, key, kind, name):
            return [(f.field, f.rule) for f in P.check_parts({"id": "acme-1", group: [{key: kind, "name": name}]})]
        self.assertEqual(found("consumables", "kind", "filter", "Flat belt"), [("consumables[0].kind", "kind")])
        self.assertEqual(found("consumables", "kind", "bag", "HEPA filter"), [("consumables[0].kind", "kind")])
        self.assertEqual(found("parts", "category", "battery", "Brush roll"), [("parts[0].category", "kind")])
        for group, key, kind, name in (("consumables", "kind", "belt", "Flat belt"), ("consumables", "kind", "belt", "Brush roll belt"),
                                       ("consumables", "kind", "bag", "Filter bag"), ("consumables", "kind", "filter", "Mop pad and filter kit"),
                                       ("parts", "category", "housing", "Filter frame"), ("parts", "category", "other", "Battery cover")):
            self.assertEqual(found(group, key, kind, name), [], name)

    def test_only_an_explicit_mark_or_matching_entry_handles_a_finding(self):
        p = page(motor_power_w=claim(960, "W"), motor_current_a=claim("3.6", "A"))
        state = lambda q, checked=(): [s for _, s in P.evaluate([q], list(checked))[0]]
        self.assertEqual(state(p), ["open"])
        q = copy.deepcopy(p); q["specs"]["motor_current_a"]["conf"] = "low"
        self.assertEqual(state(q), ["open"])
        q["specs"]["motor_current_a"]["note"] = "Doubtful: 960 W at 120 V is 8 A."
        self.assertEqual(state(q), ["doubtful"])
        entry = {"id": "acme-1", "field": "motor_power_w", "rule": "electrical", "v": 960}
        self.assertEqual(state(p, [entry]), ["checked"])
        self.assertEqual(P.evaluate([p], [{**entry, "v": 900}])[1], [{**entry, "v": 900}])

    def test_site_labels_doubtful_values_on_both_tiers(self):
        h = Html.__new__(Html); h._ref_notes = []
        for extra in ({}, {"method": "spec_table", "retrieved": "2026-11-02"}):
            c = claim("3.6", "A", **extra); self.assertNotIn(">doubtful<", h.claim(c))
            out = h.claim({**c, "conf": "low", "note": "Doubtful: too low."})
            self.assertIn(">doubtful<", out); self.assertIn("3.6", out)


if __name__ == "__main__":
    unittest.main()
