#!/usr/bin/env python3
"""Unit tests for labelled spec rows on the maker's own product page.

  python3 tools/test_spec_rows.py
"""
import hashlib, json, os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dom_lint, spec_rows
import verify_quotes as vq


def html(*blocks, title="Acme Upright Vacuum"):
    return ("<html><head><title>" + title + "</title></head><body>" + "".join(
        b if b.startswith("<") else f"<p>{b}</p>" for b in blocks) + "</body></html>").encode()


def panel(*rows):
    return "<div style='display:none'>" + "".join(f"<div>{r}</div>" for r in rows) + "</div>"


class SpecRows(unittest.TestCase):
    def test_local_decimal_comma_requires_the_same_saved_row(self):
        import validate
        def check(value="5.5", printed="5,5", unit="L", field="dust_cup_capacity",
                  loc="line 2, model line 1", code="AZ4002", saved=True, found=True):
            quote = f"Container capacity (l) {printed}"
            data = html("Model No. AZ4002", quote)
            sha = hashlib.sha256(data).hexdigest()
            record = {"sha256": sha, "source_type": "oem_web"}
            node = dict(src="numeric", loc=loc, quote=quote, v=value, unit=unit, conf="high")
            doc = dict(kind="model", tier="A", id="acme-x", brand="acme", type="canister",
                       model_number=dict(v=code, quote="Model No. " + code, src="numeric", loc="line 1"),
                       specs={field: node}, sources=["numeric"])
            with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, EVIDENCE_DIR=tmp), \
                    mock.patch.dict(validate.REG, numeric=record), \
                    mock.patch.dict(validate._SAVED, catalog={"acme": [("acme-x", code)]}, clear=True), \
                    mock.patch.object(validate, "find", return_value=[1] if found else []), \
                    mock.patch.object(validate, "find_exact", return_value=found):
                os.makedirs(os.path.join(tmp, "by-sha256"))
                with open(os.path.join(tmp, "by-sha256", sha), "wb") as f:
                    f.write(data if saved else b"wrong")
                return validate.check_node(node, "claim", "specs." + field, doc)
        self.assertFalse(check())
        for change in (dict(value="5.4"), dict(printed="15,5"), dict(printed="5,500"),
                       dict(printed="5,500", value="5.500"), dict(unit="gal"), dict(field="weight_kg"),
                       dict(loc="line 2"), dict(loc="line 2, model line 2"), dict(code="AZ4003"),
                       dict(saved=False), dict(found=False)):
            with self.subTest(change=change):
                self.assertTrue(check(**change))

    def test_metric_airflow_on_dry_vacuums(self):
        from validate import category_checks
        for typ in ("upright", "handheld", "canister", "backpack", "robot", "wet_dry"):
            with self.subTest(typ=typ):
                doc = {"type": typ, "specs": {"airflow_ls": {"v": 34, "unit": "l/s"}}}
                self.assertEqual(category_checks(doc, set()), ([], []))
        for typ, field in (("robot", "peak_hp"), ("upright", "blower"), ("steam_mop", "airflow_ls")):
            warnings = category_checks({"type": typ, "specs": {field: {}}}, set())[1]
            self.assertTrue(any("spec " + field + " " in w for w in warnings))

    def check(self, data, field="weight_lb", v="9.65", unit="lb", quote="Weight: 9.65 lbs", loc=None, typ="upright",
              source_type="oem_web", others=("AZ5000",), model="Model No. AZ4002"):
        lines = vq.extract_lines(data)
        value = quote
        if loc and "{l}" in loc:
            value, quote = "9.65 lbs", quote
        n = lines.index(value) + 1
        loc = (loc or "line {n}, model line {k}").format(n=n, l=n - 1, k=lines.index(model) + 1)
        sha = hashlib.sha256(data).hexdigest()
        doc = {"kind": "model", "tier": "A", "id": "acme-x", "brand": "acme", "type": typ,
               "model_number": {"v": "AZ4002", "src": "acme-doc", "quote": model, "loc": "x", "conf": "high"},
               "specs": {field: {"v": v, "unit": unit, "src": "acme-doc", "quote": quote, "loc": loc, "conf": "high"}},
               "sources": ["acme-doc"]}
        reg = {"acme-doc": {"sha256": sha, "source_type": source_type}}
        catalog = {"acme": [("acme-x", "AZ4002")] + [(f"acme-{c.lower()}", c) for c in others]}
        fails = []
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "by-sha256"))
            with open(os.path.join(tmp, "by-sha256", sha), "wb") as f:
                f.write(data)
            old = os.environ.get("EVIDENCE_DIR")
            os.environ["EVIDENCE_DIR"] = tmp
            try:
                vq.check_page(doc, reg, {}, fails, catalog=catalog)
            finally:
                if old is None:
                    del os.environ["EVIDENCE_DIR"]
                else:
                    os.environ["EVIDENCE_DIR"] = old
        return [f[2] for f in fails if f[1] == "specs." + field]

    def ok(self, *a, **k):
        self.assertEqual(self.check(*a, **k), [])

    def bad(self, text, *a, **k):
        got = self.check(*a, **k)
        self.assertTrue(any(text in g for g in got), f"wanted {text!r}, got {got}")

    PLAIN = ("Model No. AZ4002", "Light and quiet.", "Weight: 9.65 lbs", "Compare with AZ5000 below.")

    def test_loc(self):
        self.assertEqual(spec_rows.row_loc("line 9, model line 3"), (9, 9, 3))
        self.assertEqual(spec_rows.row_loc("lines 8 and 9, model line 3"), (8, 9, 3))
        for loc in ("line 9", "lines 8 and 9", "line 9 and title", "line 9, model line 3 or so", None):
            self.assertIsNone(spec_rows.row_loc(loc))

    def test_row_under_the_model_line(self):
        self.ok(html(*self.PLAIN))
        self.ok(html("Item: # AZ4002", "Weight", "9.65 lbs", "See also AZ5000"), quote="Weight 9.65 lbs",
                loc="lines {l} and {n}, model line {k}", model="Item: # AZ4002")

    def test_without_the_row_loc_the_old_rule_still_applies(self):
        self.bad("spec quote does not contain the model code", html(*self.PLAIN), loc="line {n}")

    def test_value_unit_and_label_must_match(self):
        page = html(*self.PLAIN)
        self.bad("the claim records 9.5 lb", page, v="9.5")
        self.bad("the claim records 9.65 kg", page, unit="kg")
        self.bad("does not print hose_length_ft", page, field="hose_length_ft", unit="ft")
        self.bad("does not print weight_lb", html("Model No. AZ4002", "Shipping Weight: 9.65 lbs"), quote="Shipping Weight: 9.65 lbs")
        self.bad("does not print weight_lb", html("Model No. AZ4002", "Weight: 9 to 11 lbs"), quote="Weight: 9 to 11 lbs", v="9")

    def test_two_line_quote_is_the_whole_row(self):
        page = html("Model No. AZ4002", "Weight", "9.65 lbs")
        for quote in ("9.65 lbs", "Weight: 9.65 lbs", "Net Weight 9.65 lbs"):
            self.bad("does not match the stored quote", page, quote=quote, loc="lines {l} and {n}, model line {k}")

    def test_another_model_between_row_and_model_line(self):
        self.bad("another model number sits between", html("Model No. AZ4002", "Model No. AZ5000", "Weight: 9.65 lbs"))

    def test_row_before_the_model_line(self):
        self.bad("comes before its model line", html("Weight: 9.65 lbs", "Model No. AZ4002"))

    def test_model_line_must_be_only_this_model(self):
        for line in ("The AZ4002 is our lightest upright", "Fits AZ4002", "Models AZ4002, AZ4003"):
            self.bad("not this model's own number line", html(line, "Weight: 9.65 lbs"), model=line)

    def test_distance(self):
        facts = [f"Fact {chr(97 + i % 26)}{'x' * (i // 26 + 1)}" for i in range(160)]
        self.ok(html("Model No. AZ4002", *facts[:140], "Weight: 9.65 lbs"))
        self.bad("more than 150 lines", html("Model No. AZ4002", *facts, "Weight: 9.65 lbs"))

    def test_carousel_comparison_and_review_never_count(self):
        for wrap in ("<div class='swiper-slide'><p>Weight: 9.65 lbs</p></div>", "<div class='compare'><p>Weight: 9.65 lbs</p></div>",
                     "<div class='jdgm-rev'><p>Weight: 9.65 lbs</p></div>"):
            self.bad("spec row: quote is in", html("Model No. AZ4002", wrap))

    def test_collapsed_panel_needs_its_own_model_row(self):
        rows = ("Weight", "9.65 lbs", "ID", "AZ4002", "Similar Models", "AZ5000, AZ5001", "Color", "Green")
        pair = dict(quote="Weight 9.65 lbs", loc="lines {l} and {n}, model line {k}")
        self.ok(html(panel(*rows)), model="AZ4002", **pair)
        self.ok(html(panel("ID", "AZ4002", "Similar Models", "AZ5000, AZ5001", "Weight", "9.65 lbs")), model="AZ4002", **pair)
        self.bad("needs a model line in the same panel", html("Model No. AZ4002", panel("Weight", "9.65 lbs")), **pair)
        self.bad("needs a labelled model number", html(panel("Fits", "AZ4002", "Weight", "9.65 lbs")), model="AZ4002", **pair)

    def test_collapsed_table_under_a_visible_technical_data_heading(self):
        table = "<div hidden><table><tr><td>Weight (lb)</td><td>9.65</td></tr></table></div>"
        row = dict(quote="Weight (lb)      9.65", loc="line {n}, model line {k}")
        found = lambda *blocks: set(spec_rows.find({"type": "upright"}, html(*blocks), ["AZ4002"], ["AZ5000"], [], "oem_web"))
        self.assertEqual(found("Order number: AZ4002", "<h2>Technical data</h2>", table), {"weight_lb"})
        for blocks in (("Order number: AZ4002", "<h2>You may also like</h2>", table), ("Order number: AZ4002", table),
                       ("<h2>Technical data</h2>", table, "Order number: AZ4002"), ("Technical data", "Order number: AZ4002", table),
                       ("Order number: AZ4002", "<h2>AZ5000</h2>", "<h2>Technical data</h2>", table)):
            self.assertEqual(found(*blocks), set(), blocks)

    def test_german_order_number_and_technical_data_heading(self):
        table = "<div hidden><table><tr><td>Gewicht ohne Zubehör (kg)</td><td>8.6</td></tr></table></div>"
        found = lambda *blocks: set(spec_rows.find({"type": "upright"}, html(*blocks), ["AZ4002"], ["AZ5000"], [], "oem_web"))
        self.assertEqual(found("Bestellnummer: AZ4002", "<h2>Technische Daten</h2>", table), {"weight_kg"})
        for blocks in (("Bestellnummer: AZ5000", "<h2>Technische Daten</h2>", table),  # another model's number
                       ("Bestellnummer: AZ4002, AZ5000", "<h2>Technische Daten</h2>", table),
                       ("Bestellnummer: AZ4002", "<h2>AZ5000</h2>", "<h2>Technische Daten</h2>", table),
                       ("Passend für AZ4002", "<h2>Technische Daten</h2>", table),  # an accessory that fits this model
                       ("Bestellnummer: AZ4002", "<h2>Das könnte Sie interessieren</h2>", table)):
            self.assertEqual(found(*blocks), set(), blocks)

    def test_round_charge_times_and_weights_that_name_the_machine(self):
        for value in ("Approx. 3.5 hours", "Approximately 3.5 hours", "about 3.5 h", "≤ 3.5 h"):
            self.assertEqual(spec_rows.read_row("charge_time_h", "stick", "Charging Time", value), ("3.5", "h"))
        self.assertIsNone(spec_rows.read_row("charge_time_h", "stick", "Charging Time", "< 3.5 h or 5 h"))
        self.assertEqual(spec_rows.read_row("weight_kg", "robot", "Net Weight", "Robot 4.96kg"), ("4.96", "kg"))
        self.assertEqual(spec_rows.read_row("weight_lb", "wet_clean", "Net Weight", "Wet Dry Vacuum Cleaner ：12.35 lb"), ("12.35", "lb"))
        self.assertIsNone(spec_rows.read_row("weight_kg", "robot", "Net Weight", "Dock 4.96kg"))
        self.assertEqual(spec_rows.read_row("dimensions", "robot", "Robot (W × D × H)", "352*350*79.8 mm"), ("352*350*79.8 mm", None))
        self.assertIsNone(spec_rows.read_row("dimensions", "robot", "Robot & Dock (W × D × H)", "402*494*450 mm"))

    def test_heading_that_repeats_the_page_title_is_a_model_line(self):
        top, far = "<h1>Acme AZ4002 Upright Vacuum</h1>", ["Dust bag for AZ5000 and AZ4002"] + ["Points."] * 160
        row = dict(model="Acme AZ4002")
        self.ok(html(top, *far, "<h3>Acme AZ4002</h3>", "Weight: 9.65 lbs"), **row)
        for heading in ("<p>Acme AZ4002</p>", "<h3>Best AZ4002</h3>", "<h3>Acme AZ4002 Upright</h3>"):  # plain text, not the title's words, not only the model
            self.bad("not this model's own", html(top, *far, heading, "Weight: 9.65 lbs"), model=heading[3:-4] if heading[1] == "p" else heading[4:-5])
        self.bad("not this model's own", html("<h1>Acme AZ4002+ Upright Vacuum</h1>", "<h3>Acme AZ4002</h3>", "Weight: 9.65 lbs"), **row)
        self.bad("another model number", html(top, "<h3>Acme AZ4002</h3>", "Dust bag for AZ5000", "Weight: 9.65 lbs"), **row)

    def test_filter_number_in_brackets_is_not_another_model(self):
        self.ok(html("Model No. AZ4002", "Easy to empty, with a washable filter (AZF100)", "Weight: 9.65 lbs"))
        self.bad("another model number", html("Model No. AZ4002", "Easy to empty, with a washable filter (AZ5000)", "Weight: 9.65 lbs"))

    def test_rows_behind_a_learn_more_button(self):
        top, more = ("Product Name AZ4002", "Suction 20,000Pa"), panel("Dust Bag Capacity 4L", "Weight: 9.65 lbs")
        row = dict(model="Product Name AZ4002")
        self.ok(html(*top, more), **row)
        self.ok(html("Product Name", "AZ4002", "Suction 20,000Pa", more), model="AZ4002")
        need = "needs a model line in the same panel"
        for blocks in (("Product Name AZ4002", more),  # the list shows no row, so the panel may be anything
                       (*top, "<h3>Dock</h3>", more), (*top, "<div style='display:none'><h3>Dock</h3></div>", more),  # another list starts
                       (*top, panel("Dust Bag Capacity 4L"), "Learn More", panel("Weight: 9.65 lbs")),  # a second panel
                       (*top, "x" * 200, more)):
            self.bad(need, html(*blocks), **row)
        self.bad(need, html("Model No. AZ4002", "Suction 20,000Pa", more))  # only a named product row starts such a list
        self.bad("another model number", html(*top, panel("Fits AZ5000", "Weight: 9.65 lbs")), **row)

    def test_two_values_on_one_line(self):
        def fields(line, typ="upright"):
            return {k: (c["v"], c["unit"]) for k, c in spec_rows.find({"type": typ}, html("Model No. AZ4002", line), ["AZ4002"], [], [], "oem_web").items()}
        self.assertEqual(fields("Electrical Ratings: 120V 60Hz 11.6 Amps", "wet_dry"), {"voltage_v": ("120", "V"), "motor_current_a": ("11.6", "A")})
        self.assertEqual(spec_rows.readings(["Cord Length 30 Ft   Weight 13 Lbs"], 1, 1), [("Cord Length", "30 Ft"), ("Weight", "13 Lbs")])
        self.assertEqual(spec_rows.readings(["Cord Length 30 Ft   Best in class"], 1, 1), [("Cord Length 30 Ft", "Best in class")])
        self.assertEqual(fields("Run Time Up to 40 mins", "stick"), {"runtime_min": ("40", "min")})

    def test_cells_printed_twice(self):
        self.assertEqual(spec_rows.readings(["Machine Weight  Machine Weight", "9.65 lbs  9.65 lbs"], 1, 2), [("Machine Weight", "9.65 lbs")])
        self.assertEqual(spec_rows.readings(["Weight  Weight", "9.65 lbs  9.85 lbs"], 1, 2), [("Weight  Weight", "9.65 lbs  9.85 lbs")])

    def test_title_with_the_series_number(self):
        def fields(title, own="4275F"):
            return set(spec_rows.find({"type": "wet_clean"}, html(f"Model No. {own}", "Weight: 10.6 lbs", title=title), [own], ["4275", "3800"], [], "oem_web"))
        self.assertEqual(fields("CrossWave HydroScrub 4275"), {"weight_lb"})
        self.assertEqual(fields("CrossWave 3800"), set())
        self.assertEqual(fields("CrossWave HydroScrub 4275", own="42751"), set())  # a different number, not the store's letter

    def test_source_and_title(self):
        for kind in ("retailer_listing", "oem_manual", "press_release"):
            self.bad("maker's own product page", html(*self.PLAIN), source_type=kind)
        self.bad("title names another model", html(*self.PLAIN, title="Acme AZ5000 Upright"))

    def test_dirty_tank_means_different_things(self):
        for typ, field in (("carpet_cleaner", "dirty_tank_capacity"), ("upright", "dust_cup_capacity")):
            self.assertEqual(spec_rows.read_row(field, typ, "Dirty Tank Capacity", "1 L"), ("1", "L"))
        self.assertIsNone(spec_rows.read_row("dirty_tank_capacity", "upright", "Dirty Tank Capacity", "1 L"))
        self.assertIsNone(spec_rows.read_row("dust_cup_capacity", "carpet_cleaner", "Dirty Tank Capacity", "1 L"))
        self.assertEqual(spec_rows.read_row("tank_capacity_gal", "wet_dry", "Dirty Tank Capacity", "4 gallon"), ("4", "gal"))

    def test_a_robots_water_tank_has_its_own_field(self):
        self.assertEqual(spec_rows.read_row("water_tank_capacity", "robot", "Water Tank Capacity", "350ml"), ("350", "ml"))
        self.assertEqual(spec_rows.read_row("clean_tank_capacity", "robot", "Clean Tank Capacity", "0.4 L"), ("0.4", "L"))
        self.assertIsNone(spec_rows.read_row("clean_tank_capacity", "robot", "Water Tank Capacity", "350ml"))
        self.assertEqual(spec_rows.read_row("clean_tank_capacity", "wet_clean", "Water Tank Capacity", "350ml"), ("350", "ml"))
        self.assertIsNone(spec_rows.read_row("water_tank_capacity", "wet_clean", "Water Tank Capacity", "350ml"))

    def test_power_rating_goes_to_the_printed_unit(self):
        self.assertEqual(spec_rows.read_row("motor_current_a", "upright", "Power Rating", "3 Amps"), ("3", "A"))
        self.assertIsNone(spec_rows.read_row("voltage_v", "upright", "Power Rating", "3 Amps"))
        self.assertEqual(spec_rows.read_row("voltage_v", "stick", "Power Rating", "25.2V"), ("25.2", "V"))

    def test_drum_vac_units_and_motor_feature(self):
        model = "Model No. AZ4002"
        for field, text, value, unit in (
                ("motor_power_w", "Wattage: 1500W Watts", "1500", "W"),
                ("tank_capacity_gal", "Dirt Tank Capacity: 23L L", "23", "L"),
                ("motor_current_a", "11-Amp Motor: Delivers powerful cleaning performance.", "11", "A")):
            self.ok(html(model, text), field, value, unit, text, typ="wet_dry")
            for wrong in ("Not " + text, "Except AZ4002 " + text, text + " for AZ4002X"):
                self.assertTrue(self.check(html(model, wrong), field, value, unit, wrong, typ="wet_dry"))
            self.assertTrue(self.check(html(model, "Model No. AZ5000", text), field, value, unit, text, typ="wet_dry"))
            self.assertTrue(self.check(html(model, f"<nav>{text}</nav>"), field, value, unit, text, typ="wet_dry"))
        for text in ("Dirt Tank Capacity: 23L gal", "Clean Tank Capacity: 23L L"):
            self.assertTrue(self.check(html(model, text), "tank_capacity_gal", "23", "L", text, typ="wet_dry"))
        for text in ("Wattage: 1500W Volts", "Dock Wattage: 1500W Watts"):
            self.assertTrue(self.check(html(model, text), "motor_power_w", "1500", "W", text, typ="wet_dry"))

    def test_find_skips_charger_ratings_and_conflicts(self):
        page = {"type": "robot"}
        data = html("Model No. AZ4002", "Weight: 7.5 lbs", "Voltage: 120 volts", "Wattage: 650 watts", "Cord Length: 4 ft")
        self.assertEqual(set(spec_rows.find(page, data, ["AZ4002"], [], None, "oem_web")), {"weight_lb"})
        twice = html("Model No. AZ4002", "Weight: 7.5 lbs", "Weight: 9 lbs")
        self.assertEqual(spec_rows.find(page, twice, ["AZ4002"], [], None, "oem_web"), {})

    def test_find_leaves_out_an_impossible_robot_size(self):
        self.assertEqual(self.found("robot", "Robot Dimensions: 13.78 x 13.89 x 3.14 inches"), {"dimensions"})
        self.assertEqual(self.found("robot", "Robot Dimensions: 13.78 x 133.89 x 3.14 inches"), set())
        self.assertEqual(self.found("robot", "Robot Dimensions: 350 x 353 x 79.8 mm"), {"dimensions"})

    def found(self, kind, *rows):
        return set(spec_rows.find({"type": kind}, html("Model No. AZ4002", *rows), ["AZ4002"], [], None, "oem_web"))

    def test_find_leaves_out_dock_and_charger_power(self):
        life = "Battery Life (mins): 90"
        for rows in (("Wattage: 650 watts", "Amperage: 1.5 amps"), ("Voltage: 14.4 volts", "Wattage: 650 watts"),
                     ("Voltage: 21.6 volts", "Wattage: 380 watts", "Amperage: 3.75 amps")):
            self.assertFalse(self.found("robot", life, *rows) & {"motor_power_w", "motor_current_a"}, rows)
        self.assertLessEqual({"motor_power_w", "motor_current_a", "voltage_v"},
                             self.found("robot", life, "Voltage: 14.4 volts", "Wattage: 35 watts", "Amperage: 2.4 amps"))

    def test_metric_units_and_table_rows(self):
        for typ, line, field, want in (
                ("wet_dry", "Weight without accessories (kg)     14.2", "weight_kg", ("14.2", "kg")),
                ("wet_dry", "Container capacity (l)     30", "tank_capacity_gal", ("30", "L")),
                ("canister", "Container capacity (l)     12", "dust_cup_capacity", ("12", "L")),
                ("canister", "Sound pressure level (dB(A))     63", "sound_dba", ("63", "dB(A)")),
                ("canister", "Gewicht ohne Zubehör (kg)     5,6", "weight_kg", ("5.6", "kg")),
                ("canister", "Cable length (m)     7.5", "cord_length_ft", ("7.5", "m")),
                ("stick", "Battery charging time (min)     220", "charge_time_h", ("220", "min"))):
            self.assertEqual(spec_rows.read_row(field, typ, *spec_rows.parts([line], 1, 1)), want, line)
        for typ, line, field in (
                ("wet_dry", "Weight incl. packaging (kg)     17.1", "weight_kg"),
                ("wet_dry", "Weight without accessories (lb)     31", "weight_kg"),
                ("wet_dry", "Voltage (V)     220 - 240", "voltage_v"),
                ("floor_scrubber", "Voltage (power supply for battery charger) (V)     120", "voltage_v"),
                ("floor_scrubber", "Container capacity (l)     30", "dust_cup_capacity"),
                ("canister", "Weight (kg)     5     Cable length (m)     7", "weight_kg"),
                ("canister", "Weight (kg)     5,600", "weight_kg")):
            label, value = spec_rows.parts([line], 1, 1)
            self.assertIsNone(label and spec_rows.read_row(field, typ, label, value), line)

    def test_battery_and_dimension_rows_are_text(self):
        for field, value in (("battery", "Lithium Ion"), ("battery", "20V MAX* Lithium Ion"), ("battery", "7 x 2,500mAh"),
                             ("dimensions", "13.8 × 13.8 × 3.8in"), ("dimensions", '12.5"x13"x44"'), ("dimensions", "13.78in(350mm) x 13.78in(350mm) x 3.81in(97mm)")):
            label = "Battery Type" if field == "battery" else "Product Dimensions"
            self.assertEqual(spec_rows.read_row(field, "stick", label, value), (value, None))
            self.ok(html("Model No. AZ4002", f"{label}: {value}"), field, value, None, f"{label}: {value}")
        self.bad("the claim records Nickel", html("Model No. AZ4002", "Battery Type: Lithium Ion"), "battery", "Nickel", None, "Battery Type: Lithium Ion")
        for field, label, value in (("battery", "Battery", "lasts longer with lithium ion care"), ("battery", "Battery Included", "Yes"), ("battery", "Battery Type", "AA"),
                                    ("dimensions", "Base Station Dimensions", "13 x 14 x 15in"), ("dimensions", "Dimensions", "13 x 14in")):
            self.assertIsNone(spec_rows.read_row(field, "stick", label, value))
        self.assertIsNone(spec_rows.read_row("dimensions", "robot", "Product Dimensions", "13 x 14 x 15in"))  # may be the dock
        self.assertEqual(spec_rows.read_row("dimensions", "robot", "Robot Dimensions (in)", "3.4 x 13.3 x 13.3"), ("3.4 x 13.3 x 13.3", "in"))
        self.assertIsNone(spec_rows.read_row("dimensions", "stick", "Product Dimensions (LxWxH)", "200*250*1100"))  # no unit

    def test_robot_measured_with_its_sensor_down_and_up(self):
        data = html("Model No. AZ4002", "<table><tr><td>Robot Vacuum Dimensions</td><td>13 x 13 x 3.8in (Retracted LDS)</td><td>13 x 13 x 4.7in (Lifted LDS)</td></tr></table>")
        both = next(line for line in vq.extract_lines(data) if "LDS" in line)
        self.ok(data, "dimensions", "13 x 13 x 3.8in (Retracted LDS) 13 x 13 x 4.7in (Lifted LDS)", None, both, typ="robot")
        self.assertIsNone(spec_rows.read_row("dimensions", "robot", *map(str, spec_rows.parts([both.replace("Retracted LDS", "AZ5000")], 1, 1))))  # two models side by side

    def test_product_name_row_is_a_model_line(self):
        self.ok(html("Product Name AZ4002 Wet and Dry Vacuum", "Weight: 9.65 lbs"), model="Product Name AZ4002 Wet and Dry Vacuum")
        self.bad("not this model's own", html("Product Name AZ4002 / AZ5000", "Weight: 9.65 lbs"), model="Product Name AZ4002 / AZ5000")

    def test_find_leaves_out_the_docks_size_and_metres_called_feet(self):
        def fields(*blocks, typ="robot"):
            return set(spec_rows.find({"type": typ}, html("Model No. AZ4002", *blocks), ["AZ4002"], [], [], "oem_web"))
        self.assertEqual(fields("Robot Dimensions (in): 13 x 13 x 4", "Dock Dimensions (in): 8 x 6 x 11"), {"dimensions"})
        self.assertEqual(fields("Robot Dimensions (in): 8 x 6 x 11", "Dock Dimensions (in): 8 x 6 x 11"), set())
        self.assertEqual(fields("Robot Dimensions (in): 8.4 (L) x 6.8 (W) x 11.4 (H)"), set())
        self.assertEqual(fields("Robot Vacuum Dimensions: 350 x 350 x 96.3mm"), {"dimensions"})
        self.assertEqual(fields("Hose Length: 1.7 feet", typ="canister"), set())
        self.assertEqual(fields("Hose Length: 7 feet", typ="canister"), {"hose_length_ft"})

    def test_find_leaves_out_a_battery_on_a_corded_machine(self):
        def fields(*blocks, typ="upright"):
            return set(spec_rows.find({"type": typ}, html("Model No. AZ4002", *blocks), ["AZ4002"], [], [], "oem_web"))
        self.assertEqual(fields("Battery Capacity: 5200 mAh"), {"battery"})
        self.assertEqual(fields("Battery Capacity: 5200 mAh", "Cord Length: 25 ft") & {"battery"}, set())

    def test_rows_with_one_space_or_none(self):
        for row, want in (("Robot Vacuum Weight 9.9 lbs (4.5kg)", ("9.9", "lb")), ("Vacuum Body Weight3.88lbs", ("3.88", "lb"))):
            self.assertEqual(spec_rows.read_row("weight_lb", "robot", *spec_rows.parts([row], 1, 1)), want)
        self.assertEqual(spec_rows.read_row("suction_pa", "robot", *spec_rows.parts(["Maximum Suction (Pa) 35,000Pa"], 1, 1)), ("35000", "Pa"))
        for prose in ("Weight 9.9 lbs lighter than before", "Suction power that never fades", "Weight 9.9 lbs (with the dock)"):
            label, value = spec_rows.parts([prose], 1, 1)
            self.assertFalse(label and (spec_rows.read_row("weight_lb", "robot", label, value) or spec_rows.read_row("suction_pa", "robot", label, value)))

    def test_h1_is_a_model_line_only_when_it_is_the_page_title(self):
        head = "<h1>Acme AZ4002 Upright Vacuum</h1>"
        self.ok(html(head, "Weight: 9.65 lbs"), model="Acme AZ4002 Upright Vacuum")
        self.bad("not this model's own", html("<h1>Other</h1>", head, "Weight: 9.65 lbs"), model="Acme AZ4002 Upright Vacuum")
        self.bad("not this model's own", html("<h1>Acme AZ4002 and AZ5000</h1>", "Weight: 9.65 lbs"), model="Acme AZ4002 and AZ5000")
        self.bad("not this model's own", html("<h2>Acme AZ4002 Upright Vacuum</h2>", "Weight: 9.65 lbs"), model="Acme AZ4002 Upright Vacuum")

    def test_model_label_above_and_small_heading_labels(self):
        self.ok(html("<h3>Model</h3>", "Acme Whirl AZ4002", "<h3>Weight</h3>", "9.65 lbs"), quote="Weight 9.65 lbs",
                loc="lines {l} and {n}, model line {k}", model="Acme Whirl AZ4002")
        self.bad("not this model's own", html("<h3>Fits</h3>", "Acme Whirl AZ4002", "Weight: 9.65 lbs"), model="Acme Whirl AZ4002")
        self.bad("not this model's own", html("Model", "AZ4002, AZ4002B", "Weight: 9.65 lbs"), model="AZ4002, AZ4002B")

    def test_part_numbers_and_own_name_are_not_other_models(self):
        self.ok(html("Model No. AZ4002", "Replacement Filter:", "AZ5000", "Weight: 9.65 lbs"))
        self.bad("another model", html("Model No. AZ4002", "Compare with:", "AZ5000", "Weight: 9.65 lbs"))
        self.bad("another model", html("Model No. AZ4002", "Replacement Filter:", "AZ5000 upright", "Weight: 9.65 lbs"))
        glued = vq.brand_code_patterns(["Whirl2.0", "Whirl4.5"])
        self.assertFalse(spec_rows._names_other(["Clean Water Capacity1.0 Gallons"], 1, ["Whirl2.0"], ["Whirl4.5"], glued + [__import__("re").compile(r"[A-Za-z]+\d\.\d")]))
        pats = vq.brand_code_patterns(["L40s Ultra", "L40s Ultra AE"])
        self.assertFalse(spec_rows._names_other(["L40s Ultra AE is quiet"], 1, ["L40s Ultra AE"], ["L40s Ultra"], pats))
        self.assertTrue(spec_rows._names_other(["L40s Ultra AE is quiet"], 1, ["L40s Ultra"], ["L40s Ultra AE"], pats))
        self.assertTrue(spec_rows._names_other(["Better than L40s Ultra"], 1, ["L40s Ultra AE"], ["L40s Ultra"], pats))

    def test_motor_amps_label(self):
        self.assertEqual(spec_rows.read_row("motor_current_a", "carpet_cleaner", *spec_rows.parts(["Motor Amps10 Amps"], 1, 1)), ("10", "A"))

    def test_glued_sizes_are_not_models(self):
        pats = [__import__("re").compile(r"(?i)\b(?:height|capacity)\d+(?:\.\d+)?")]
        for row in ("Assembled Unit Height45.25 In", "Detergent Capacity16 Ounces"):
            self.assertFalse(spec_rows._names_other([row], 1, ["WH21000"], [], pats), row)
        for row in ("Height45 upright", "Height45.25 Indigo", "Capacity16"):
            self.assertTrue(spec_rows._names_other([row], 1, ["WH21000"], [], pats), row)

    def test_the_makers_short_form_between_the_model_line_and_the_row(self):
        def between(text, own, others):
            return spec_rows._another_between([own, text, "Weight 22 lbs"], 2, [own], others, vq.brand_code_patterns([own, *others]))
        riccar = ["R30D", "R30D.6", "R30P", "R30"]
        self.assertFalse(between("The R30D is a dual-motor vacuum.", "R30D.8", riccar))
        for text in ("The R30D.6 is a dual-motor vacuum.", "The R30P has more tools.", "The R30 is the flagship."):
            self.assertTrue(between(text, "R30D.8", riccar), text)
        self.assertTrue(between("The R30D.8 is newer.", "R30D", ["R30D.8"]))
        hub = ["H60 Hub", "H60 Hub Pro", "H60"]
        self.assertFalse(between("The Roborock H60 Hub Series is quiet.", "H60 Hub Ultra", hub))
        for text in ("The Roborock H60 Hub is quiet.", "The H60 Hub Pro Series is quiet.", "The H60 Hub Series and the H60 Hub differ."):
            self.assertTrue(between(text, "H60 Hub Ultra", hub), text)

    def test_order_number_is_a_model_line(self):
        self.assertTrue(spec_rows.identity_line("Order number: 1.148-281.0", ["1.148-281.0"]))
        self.assertFalse(spec_rows.identity_line("Order number: 1.148-282.0", ["1.148-281.0"]))

    def test_implausible_values_are_left_out_unless_confirmed(self):
        def claim(value, unit): return {"v": value, "unit": unit, "quote": f"{value} {unit}"}
        doc, new = {"id": "acme-1", "type": "carpet_cleaner"}, {"hose_length_ft": claim("54", "ft"), "cord_length_ft": claim("15", "ft")}
        self.assertEqual(spec_rows.implausible(doc, new, []), {"hose_length_ft"})
        entry = {"id": "acme-1", "field": "hose_length_ft", "rule": "range", "v": "54", "why": "confirmed"}
        self.assertEqual(spec_rows.implausible(doc, new, [entry]), set())

    def test_find_leaves_out_weights_with_the_dock_or_carton(self):
        for kind, pounds, kept in (("robot", 26.9, False), ("robot", 7.5, True), ("carpet_cleaner", 52.4, False), ("carpet_cleaner", 18, True)):
            self.assertEqual("weight_lb" in self.found(kind, f"Weight: {pounds} lbs"), kept, (kind, pounds))

    def test_find_leaves_out_what_the_product_text_contradicts(self):
        text = "Clean the whole car with its {} hose and a 15-foot power cord."
        rows = ("Model No. AZ4002", "Hose Length: 4 ft", "Power Cord Length: 15 ft")
        for said, kept in (("4.5-foot", {"cord_length_ft"}), ("4-foot", {"cord_length_ft", "hose_length_ft"})):
            self.assertEqual(set(spec_rows.find({"type": "upright"}, html(*rows, text.format(said)), ["AZ4002"], [], None, "oem_web")), kept)

    def test_add_specs_changes_nothing_else(self):
        new = {"weight_lb": {"v": "9.65", "unit": "lb", "quote": "Weight: 9.65 lbs"}}
        self.assertEqual(spec_rows.add_specs("id: a\nspecs: {}\nstatus: stub\n", new),
                         "id: a\nspecs:\n  weight_lb:\n    v: '9.65'\n    unit: lb\n    quote: 'Weight: 9.65 lbs'\nstatus: stub\n")
        old = "id: a\nspecs:\n  color:\n    v: \"red\"\nstatus: stub\n"
        self.assertTrue(spec_rows.add_specs(old, new).startswith("id: a\nspecs:\n  color:\n    v: \"red\"\n  weight_lb:\n"))
        self.assertTrue(spec_rows.add_specs("id: a\nstatus: stub\n", new).startswith("id: a\nstatus: stub\nspecs:\n  weight_lb:\n"))



class PageStatus(unittest.TestCase):
    """The site shows this, so a page that gains specs stops being called a stub."""

    def test_status_follows_the_facts(self):
        import page_status
        claim = lambda v: {"v": v, "src": "s", "quote": str(v)}
        page = {"model_number": claim("AZ4002"), "type_basis": claim("upright"), "status": "stub"}
        self.assertEqual(page_status.earned_status(page), "stub")
        self.assertEqual(page_status.earned_status({**page, "specs": {"weight_lb": claim(9)}}), "stub")  # three facts
        specs = {k: claim(n) for n, k in enumerate(("weight_lb", "voltage_v", "cord_length_ft", "hose_length_ft"))}
        self.assertEqual(page_status.earned_status({**page, "specs": specs}), "partial")
        self.assertEqual(page_status.earned_status({**page, "aliases": [claim(n) for n in range(9)]}), "stub")  # identity only
        filled = {**page, "specs": specs, "consumables": [{"part_number": claim(n)} for n in range(3)]}
        self.assertEqual(page_status.earned_status(filled), "partial")
        self.assertEqual(page_status.earned_status({**filled, "issues": [1], "maintenance": [1]}), "full")
        family = {"specs": specs, "consumables": filled["consumables"]}
        self.assertEqual(page_status.earned_status({**page, "inherit_from_family": True}, family), "partial")
        self.assertEqual(page_status.earned_status(page, family), "stub")


class RowsByStoreAddress(unittest.TestCase):
    """The page prints no model line near its spec list, but the maker's saved store list says whose address it is."""
    TITLE = "Acme Glide 40 Upright Vacuum"
    PAGE = (f"<h1>{TITLE}</h1>", "Light and quiet.", "<h2>Specifications</h2>", "Weight: 9.65 lbs", "<h2>Reviews</h2>")

    def check(self, *blocks, record=None, url="https://us.acme.com/products/glide-40?variant=7", shop_url="https://us.acme.com/products.json?limit=250",
              cited=True, title=TITLE, head="Specifications", v="9.65", ident=5, shop_type="oem_web"):
        data = html(*(blocks or self.PAGE), title=title)
        shop = json.dumps({"products": [{"id": 5, "title": self.TITLE, "handle": "glide-40", "variants": [{"sku": "AZ4002"}], **(record or {})}]}).encode()
        lines = vq.extract_lines(data)
        doc = {"kind": "model", "tier": "A", "id": "acme-x", "brand": "acme", "type": "upright", "sources": ["acme-doc"] + ["acme-shop"] * cited,
               "model_number": {"v": "AZ4002", "src": "acme-shop", "quote": "AZ4002", "loc": "store record 5", "conf": "high"},
               "specs": {"weight_lb": {"v": v, "unit": "lb", "src": "acme-doc", "quote": "Weight: 9.65 lbs", "conf": "high",
                                       "loc": f"line {lines.index('Weight: 9.65 lbs') + 1}, heading line {lines.index(head) + 1}, " + (f"store record {ident}" if ident else "page title")}}}
        reg = {"acme-doc": {"url": url, "source_type": "oem_web"}, "acme-shop": {"url": shop_url, "source_type": shop_type}}
        fails = []
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "by-sha256"))
            for key, body in (("acme-doc", data), ("acme-shop", shop)):
                reg[key]["sha256"] = hashlib.sha256(body).hexdigest()
                with open(os.path.join(tmp, "by-sha256", reg[key]["sha256"]), "wb") as f:
                    f.write(body)
            with mock.patch.dict(os.environ, EVIDENCE_DIR=tmp):
                vq.check_page(doc, reg, {}, fails, catalog={"acme": [("acme-x", "AZ4002"), ("acme-y", "AZ5000")]})
        return [f[2] for f in fails if f[1] == "specs.weight_lb"]

    def bad(self, text, *blocks, **kw):
        got = self.check(*blocks, **kw)
        self.assertTrue(any(text in g for g in got), f"wanted {text!r}, got {got}")

    def test_loc(self):
        self.assertEqual(spec_rows.address_loc("line 9, heading line 3, store record 5"), (9, 9, 3, 5))
        self.assertEqual(spec_rows.address_loc("lines 8 and 9, heading line 3, store record 5"), (8, 9, 3, 5))
        for loc in ("line 9, store record 5", "line 9, model line 3", "line 9, heading line 3", None):
            self.assertIsNone(spec_rows.address_loc(loc))

    def test_the_row_counts(self):
        self.assertEqual(self.check(), [])
        self.assertEqual(self.check(url="https://web.archive.org/web/20261101000000/https://us.acme.com/products/glide-40"), [])

    def test_an_exact_title_needs_no_record(self):
        self.assertEqual(spec_rows.address_loc("line 9, heading line 3, page title"), (9, 9, 3, 0))
        own = {"title": "Acme Glide AZ4002", "ident": 0, "cited": False}
        self.assertEqual(self.check(**own), [])
        for title in ("Acme Glide AZ4002 Pro", "Acme Glide AZ40", "Acme Glide 40", "Acme AZ4002C"):
            self.bad("page title is not exactly this model", **{**own, "title": title})
        self.bad("title names another model", "<h1>Acme AZ5000 Upright</h1>", *self.PAGE[1:], **own)
        self.assertEqual(self.check("<h1>Glide4002</h1>", *self.PAGE[1:], **own), [])  # the machine's nickname
        self.bad("another model number", self.PAGE[0], "<h2>Specifications</h2>", "Acme AZ5000", "Weight: 9.65 lbs", **own)

    def test_additional_information_heads_only_its_table(self):
        own = {"title": "Acme Glide AZ4002", "ident": 0, "cited": False, "head": "Additional information"}
        h1, head, row = self.PAGE[0], "<h2>Additional information</h2>", "<table><tr><td>{}</td></tr></table>".format
        self.assertEqual(self.check(h1, head, row("Color: red"), row("Weight: 9.65 lbs"), **own), [])
        self.bad("not a specifications heading", h1, head, "Some words.", row("Weight: 9.65 lbs"), **own)
        self.bad("not a specifications heading", h1, head, "Weight: 9.65 lbs", **own)
        self.bad("not a specifications heading", h1, head, row("Weight: 9.65 lbs"), **{**own, "ident": 5, "cited": True, "title": self.TITLE})

    def test_the_record_must_be_this_model_at_this_address(self):
        none = "not this model at this page's address"
        self.bad(none, record={"handle": "glide-40-pro"})
        self.bad(none, url="https://us.acme.com/products/glide-40-pro")
        self.bad(none, url="https://shop.example.com/products/glide-40")
        self.bad(none, record={"variants": [{"sku": "AZ4002"}, {"sku": "AZ4003"}]})  # sold under one page with another number
        self.bad(none, record={"variants": [{"sku": "AZ5000"}]})
        self.bad(none, ident=6)
        self.bad(none, cited=False)
        self.bad(none, shop_type="retailer_listing")

    def test_the_page_must_still_be_that_product(self):
        self.bad("does not print the store record's title", record={"title": "Acme Glide 40 Plus Upright Vacuum"})
        self.bad("title names another model", title="Acme AZ5000 Upright")

    def test_the_row_must_stand_in_the_spec_list(self):
        h1 = self.PAGE[0]
        self.bad("not a specifications heading", h1, "<h2>In the box</h2>", "Weight: 9.65 lbs", head="In the box")
        self.bad("not a specifications heading", h1, "Specifications", "Weight: 9.65 lbs")  # a menu entry or a tab
        self.bad("line numbers do not fit", h1, "Weight: 9.65 lbs", "<h2>Specifications</h2>")
        self.bad("lines from its heading", h1, "<h2>Specifications</h2>", *[f"Fact {'x' * n}" for n in range(1, 62)], "Weight: 9.65 lbs")

    def test_other_machines(self):
        h1, head = self.PAGE[0], "<h2>Specifications</h2>"
        self.bad("another model number sits between", h1, head, "AZ5000", "Weight: 9.65 lbs")
        self.bad("a comparison starts", h1, head, "Glide 40 vs. Glide 50", "Weight: 9.65 lbs")
        self.bad("quote is in", h1, head, "<div class='compare'><p>Weight: 9.65 lbs</p></div>")
        self.bad("more than one weight_lb", h1, head, "Weight: 9.65 lbs", "<h2>Details</h2>", "Weight: 11 lbs")

    def test_the_value_must_match(self):
        self.bad("the claim records 9.5 lb", v="9.5")


class OrderNumberPages(unittest.TestCase):
    """Kärcher's own pages, which name the machine by order number."""
    OWN, OTHER = ["1.628-260.0"], ["1.628-270.0", "WD 5"]
    H1 = "<h1>Wet and dry vacuum cleaner WD 4 S V-20/5/22</h1>"
    TABLE = "<table class='spec-table'><tr><td>Weight without accessories (kg)</td><td>7,2</td></tr></table>"

    def path(self, *names):
        return "<ul class='breadcrumb'>" + "".join(f"<li>{name}</li>" for name in names) + "</ul>"

    def found(self, *blocks, typ="wet_dry", title="WD 4 S V-20/5/22 | Kärcher International"):
        got = spec_rows.find({"type": typ}, html(*blocks, title=title).replace(b"<head>", b"<head><meta charset='utf-8'>"), self.OWN, self.OTHER, [], "oem_web")
        return {field: (claim["v"], claim["unit"]) for field, claim in got.items()}

    def test_the_end_of_the_page_path_names_the_machine(self):
        self.assertEqual(self.found(self.path("Home", "Vacuums", "WD 4 S V-20/5/22 16282600"), self.H1, self.TABLE), {"weight_kg": ("7.2", "kg")})
        for blocks in ((self.path("Home", "WD 4 S V-20/5/22 16282700"), self.H1),       # another order number
                       (self.path("Home", "WD 4 P V-20/5/22 16282600"), self.H1),       # not the name in the h1
                       (self.path("Home", "16282600"), self.H1),                        # no name
                       (self.path("WD 4 S V-20/5/22 16282600", "Accessories"), self.H1),  # not the end of the path
                       (self.path("Home", "WD 4 S V-20/5/22 16282600"), self.H1, "<h1>Accessories</h1>"),
                       ("WD 4 S V-20/5/22 16282600", self.H1)):                         # not a path
            self.assertEqual(self.found(*blocks, self.TABLE), {}, blocks)
        self.assertEqual(self.found(self.path("Home", "WD 4 S V-20/5/22 16282600"), self.H1, "<h2>WD 5</h2>", self.TABLE), {})

    def test_german_order_number_over_a_collapsed_table(self):
        table = ("<div hidden><table><tr><td>Gewicht ohne Zubehör (kg)</td><td>7.2</td></tr><tr><td>Kabellänge (m)</td><td>5</td></tr>"
                 "<tr><td>Abmessungen (L × B × H) (mm)</td><td>384 x 365 x 524</td></tr></table></div>")
        want = {"weight_kg": ("7.2", "kg"), "cord_length_ft": ("5", "m"), "dimensions": ("384 x 365 x 524", "mm")}
        for label in ("Bestellnummer", "Artikelnummer"):
            self.assertEqual(self.found(f"{label}: 1.628-260.0", "<h2>Technische Daten</h2>", table), want)
        self.assertEqual(self.found("Zubehör für 1.628-260.0", "<h2>Technische Daten</h2>", table), {})
        self.assertEqual(self.found("Bestellnummer: 1.628-270.0", "<h2>Technische Daten</h2>", table), {})
        self.assertEqual(self.found("Bestellnummer: 1.628-260.0", "<h2>Ähnliche Produkte</h2>", table), {})


class MoreLayouts(unittest.TestCase):
    def test_bosch_rows(self):
        row = spec_rows.read_row
        self.assertEqual(row("runtime_min", "stick", "Laufzeit (max)", "40 min"), ("40", "min"))
        self.assertEqual(row("charge_time_h", "stick", "Aufladezeit", "05:00 h"), ("5", "h"))
        self.assertIsNone(row("charge_time_h", "stick", "Aufladezeit", "05:30 h"))
        self.assertEqual(row("weight_kg", "stick", "Gew. betriebsbereit gemessen", "2.9 kg"), ("2.9", "kg"))
        self.assertIsNone(row("weight_kg", "robot", "Nettogewicht", "5.0 kg"))  # does not say whether the station is in it
        self.assertEqual(row("dust_cup_capacity", "robot", "Staubbehältervolumen Robot", "0.4 l"), ("0.4", "L"))
        self.assertIsNone(row("dust_cup_capacity", "robot", "Staubbehältervolumen Station", "2.5 l"))
        self.assertEqual(row("water_tank_capacity", "robot", "Wassertankvolumen Robot", "180 ml"), ("180", "ml"))
        self.assertEqual(row("dimensions", "robot", "Abmessungen des Gerätes (H x B x T)", "96x353x351 mm"), ("96x353x351 mm", None))
        self.assertIsNone(row("dimensions", "robot", "Abmessungen der Station", "111x218x73 mm"))
        self.assertIsNone(row("dimensions", "robot", "Abmessungen (L × B × H) (mm)", "111 x 218 x 73"))

    def test_bosch_title_with_the_rating_run_on(self):
        page = lambda title: html("Model No. BSS711W", title=title).replace(b"<head>", b"<head><meta charset='utf-8'>")
        other = lambda title: spec_rows._titles_name_other(page(title), ["BSS711W"], ["BSS811"], [])
        self.assertFalse(other("Akku-Staubsauger Unlimited 7 WeißBSS711W4.7 (967)Antworten: 21"))
        self.assertTrue(other("Akku-Staubsauger Unlimited 8 BSS811 4.7 (967)"))

    def test_shop_vac_electrical_line_and_motor_name(self):
        self.assertEqual(spec_rows.readings(["Electrical Ratings: 20V"], 1, 1), [("Voltage", "20V")])
        self.assertEqual(spec_rows.readings(["Electrical Ratings: 120V 60Hz 11.6 Amps"], 1, 1), [("Voltage", "120V"), ("Amps", "11.6 Amps")])
        page = lambda text: html("Item: #5914411", text, "Cord Length: 20 Feet", title="Shop-Vac 4 Gallon SVX2 Motor")
        found = lambda text: set(spec_rows.find({"type": "wet_dry"}, page(text), ["5914411"], ["5989505", "SVX2"], [], "oem_web"))
        self.assertEqual(found("This vacuum features the SVX2 Motor Technology."), {"cord_length_ft"})
        self.assertEqual(found("This vacuum replaces the 5989505."), set())

    def test_eureka_amps_of_power(self):
        self.assertEqual(spec_rows.readings(["12 amps of power"], 1, 1), [("Amps", "12 amps")])
        self.assertEqual(spec_rows.readings(["Maximum 12 amps of Power"], 1, 1), [("Amps", "12 amps")])
        self.assertEqual(spec_rows.readings(["Over 12 amps of power in a small body"], 1, 1), [])

    def test_run_time_wordings(self):
        for line, value in (("35min Long Runtime", "35min"), ("Max 50min Runtime", "50min"), ("Up to 40 Minutes of Runtime", "40 Minutes")):
            self.assertEqual(spec_rows.readings([line], 1, 1), [("Runtime", value)], line)
            self.assertEqual(spec_rows.read_row("runtime_min", "wet_clean", "Runtime", value), (value[:2], "min"))
        for line in ("35min Long Runtime in Eco mode", "Recharge in 35min, long runtime", "35min Charging"):
            self.assertEqual(spec_rows.readings([line], 1, 1), [], line)
        self.assertEqual(spec_rows.read_row("runtime_min", "wet_clean", "Running Time", "40min"), ("40", "min"))

    def test_part_rows(self):
        filters = "Filter HF-5 Washable 61840, DCF-3 68903, Pre Motor Filter 71480"
        for line, want in (("Brush Roll 622284", [("parts", "brush_roll", "Brush roll", "622284")]), ("Brushroll 53270A", [("parts", "brush_roll", "Brush roll", "53270A")]),
                           ("Belt U 66120", [("consumables", "belt", "Belt, style U", "66120")]), ("Bag CU 2772", [("consumables", "bag", "Bag, style CU", "2772")]),
                           (filters, [("consumables", "filter", n, v) for n, v in (("HF-5 washable filter", "61840"), ("DCF-3 filter", "68903"), ("Pre motor filter", "71480"))]),
                           ("Bag N/A", []), ("Filter HEPA, 1200 hours", []), ("Filtration HEPA Filter", []), ("Belt drive 1200 rpm", []), ("Filter Type H13 (EN1822)", []), ("Hose 66120", [])):
            self.assertEqual(spec_rows.part_row(line), want, line)
        title = "Acme Force Upright Vacuum SC5845D"
        def bad(v="66120", row="Belt U 66120", kind="belt", field="consumables[0].part_number", tab=True, h=title, extra="", body="Belt U 66120"):
            shell = '<div class="tab-content" role="tabpanel">{}</div>' if tab else "{}"
            page = (f"<html><head><title>{h}</title></head><body><h1>{h}</h1><p>Hello.</p>" + shell.format(f"<h6>Specifications</h6><p>Motor 10 amp</p><p>{body}</p>{extra}") + "</body></html>").encode()
            lines, rows = vq.extract_lines(page), dom_lint.index_document(page)[0]
            doc = {"kind": "model", "id": "acme-sc5845d", "brand": "acme", "model_number": {"v": "SC5845D"}}
            n, head = lines.index(row) + 1, lines.index("Specifications") + 1
            claim = {"v": v, "quote": row, "loc": f"line {n}, heading line {head}, page title"}
            return spec_rows.address_problems(field, claim, kind, page, lines, rows, ["SC5845D"], ["SC5815E"], [], "oem_web", spec_rows.title_page(doc, page))
        self.assertEqual((bad(), bad(tab=False)), ([], []))
        self.assertTrue(bad(v="66121"))
        self.assertTrue(bad(kind="filter"))
        self.assertTrue(bad(field="parts[0].part_number"))
        self.assertTrue(bad(h="Acme Force Upright Vacuum SC5815E"))
        self.assertTrue(bad(extra="<p>Belt RD 66100</p>"))  # two belts, so neither is settled
        self.assertEqual(bad(extra="<p>Belt U 66120</p>"), [])
        self.assertTrue(bad(body="Compare with SC5815E</p><p>Belt U 66120"))

    def test_untagged_specifications_heading(self):
        def bad(*body, title="Acme R10 Pro Cordless Stick Vacuum", row="Rated Power 425 W"):
            page = f"<html><head><title>{title}</title></head><body><h1>{title}</h1><p>Hello.</p>{''.join(f'<p>{x}</p>' for x in body)}</body></html>".encode()
            lines, rows = vq.extract_lines(page), dom_lint.index_document(page)[0]
            doc = {"kind": "model", "id": "acme-r10-pro", "brand": "acme", "model_number": {"v": "R10 Pro"}}
            n, head = lines.index(row) + 1, next(k for k, x in enumerate(lines, 1) if x.startswith("Specification"))
            claim = {"v": "425", "unit": "W", "quote": row, "loc": f"line {n}, heading line {head}, page title"}
            return spec_rows.address_problems("specs.motor_power_w", claim, "stick", page, lines, rows, ["R10 Pro"], ["R20"], [], "oem_web", spec_rows.title_page(doc, page))
        self.assertEqual(bad("Specifications", "Rated Power 425 W"), [])
        heading = "spec row heading line is not a specifications heading"
        self.assertIn(heading, bad("Specifications", "Text.", "Specifications", "Rated Power 425 W"))  # a tab, then the list
        self.assertIn(heading, bad("Specifications", "Running text about the machine. " * 5, "Rated Power 425 W"))
        self.assertIn(heading, bad("Specifications", *["Short line"] * 45, "Rated Power 425 W"))
        self.assertTrue(bad("Specifications", "Compare Models", "Rated Power 425 W") + bad("Specifications", "R20", "Rated Power 425 W"))

    def test_ecovacs_full_width_labels(self):
        row = spec_rows.read_row
        self.assertEqual(row("suction_pa", "robot", "vacuum level（MAX）（Pa）", "16600"), ("16600", "Pa"))
        self.assertIsNone(row("suction_pa", "robot", "vacuum level（Pa）", "16600"))  # not said to be the highest
        self.assertIsNone(row("suction_pa", "robot", "vacuum level（MAX）（Pa）", "30000Pa，16 L/s"))
        self.assertEqual(row("battery", "robot", "Battery capacity（mAh）", "6400"), ("6400", "mAh"))
        self.assertIsNone(row("battery", "robot", "Battery capacity（mAh）", "4000 SuperBoost Battery"))
        self.assertIsNone(row("battery", "robot", "Battery capacity", "6400"))
        self.assertEqual(row("dimensions", "robot", "Deebot dimension (wide/depth/height mm)", "353*351.5*98"), ("353*351.5*98", "mm"))
        for label in ("station dimension(wide/depth/height mm)", "Outer Carton Dimension(wide/depth/height mm)"):
            self.assertIsNone(row("dimensions", "robot", label, "338*276*500"))


if __name__ == "__main__":
    unittest.main()
