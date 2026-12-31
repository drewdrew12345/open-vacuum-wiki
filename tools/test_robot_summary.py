"""Check sourced robot descriptions and the labels shared with comparison tables."""
import html
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "site"))
from build import Html, count_label, features, spec_label, type_label


class RobotSummaryTests(unittest.TestCase):
    def setUp(self):
        self.model = yaml.safe_load((ROOT / "data/models/ecovacs/ecovacs-winbot-mini-2.yaml").read_text())
        self.html = Html(dict(unrendered=[], part_listings={}, known={}, recalls={}, models={},
                              brands=[self.model["brand"]]), ROOT)
        self.html._ref_notes = []

    def test_catalogue_labels_on_sources_and_reference_links(self):
        sid = "mova-gap-products-json"
        source = {"title": "MOVA page: E30 Pro", "url": "https://us.mova.tech/products.json?limit=250&page=1"}
        self.html.wiki["sources"] = {sid: source, "product": dict(title="E30 Pro")}
        body = self.html.resolve_refs("model", self.html.cite(sid, "store record 2"))
        self.assertIn('title="MOVA US product catalogue, store record 2"', body)
        self.assertIn(">MOVA US product catalogue</a>", body)
        self.assertIn("products.json?limit=250&amp;page=1", body)
        self.assertNotIn("E30 Pro", body)
        self.assertEqual(source["title"], "MOVA page: E30 Pro")
        self.assertEqual(self.html.source_label("product"), "E30 Pro")

    def test_reader_qualifications(self):
        self.assertFalse(self.html.spec_table({}))
        item = dict(v="40", unit="min", src="maker", note="Handheld in <standard> mode only.")
        table = self.html.spec_table({"runtime_min": item})
        self.assertIn('data-specs="1"', table)
        self.assertIn("Handheld in &lt;standard&gt; mode only.", table)
        for c in (item, dict(v="25–40", unit="min")):
            summary = self.html.model_summary(self.model, None, {"runtime_min": c}, [], [], [], [])
            self.assertNotIn("up to", summary)
        self.assertIn("corded and cordless", self.html.model_kind_phrase(
            {"type": "wet_dry", "subtype": "cordless_tool"}, [], {"power_configuration": {"v": "Corded/Cordless"}}))

    def test_location_notes_keep_the_reading_but_conditions_stay_beside_it(self):
        cases = [
            ("tank_capacity_gal", "Nominal tank size in the product title.", "To the max fill line."),
            ("tank_capacity_gal", "Drum volume printed on the manual cover.", "Usable capacity differs."),
            ("dust_cup_capacity", "Value on one row of this model's Rowenta product page.", "Measured with the dust compressed."),
            ("weight_kg", "Net weight.", "Without accessories."),
            ("weight_kg", "Net weight as printed.", "Machine plus accessory kit."),
            ("weight_kg", "Net weight.", "The table describes the twin-motor version."),
            ("weight_kg", "Net weight.", "The table gives one motor on line 158."),
            ("weight_lb", "Weight on the English specification row.", "The same sheet says 13 lb elsewhere."),
            ("weight_lb", "Product weight.", "Device Details list a different weight."),
            ("tank_capacity_gal", "Nominal tank size.", "Solution tank. Recovery capacity is 14 gal."),
            ("weight_kg", "Weight listed for this vacuum.", "Full unit."),
            ("weight_lb", "Shipping weight is on a separate line.", "Excludes the cord."),
            ("weight_lb", "Samsung Africa, VR05R5050WK/WB.", "With battery installed."),
            ("airflow_cfm", "Airflow printed for this model.", "Measured at the motor."),
            ("runtime_min", "Running time as printed.", "Quiet mode, on line 32."),
            ("runtime_min", "Runtime printed on this row.", "For one battery."),
            ("charge_time_h", "Charge time printed on this row.", "Approximate charging time."),
        ]
        for key, source, condition in cases:
            for note in (source, condition):
                with self.subTest(key=key, note=note):
                    specs = {key: dict(v=37, src="maker", note=note)}
                    lead = self.html.model_summary(self.model, None, specs, [], [], [], [])
                    body = self.html.spec_table(specs)
                    self.assertEqual("37" in lead, note == source)
                    self.assertEqual(note in body, note == condition)
                    self.assertIn("37", body)
                    self.assertIn(note, html.unescape(self.html._ref_notes[-1]))
        # Dirty tank capacity only appears in Specs.
        flat = dict(v=650, src="maker", note="Limit it to 450 ml when the vacuum lies flat.")
        self.assertIn("450 ml", self.html.spec_table({"dirty_tank_capacity": flat}))
        doubtful = dict(v=37, conf="low", note="Doubtful: conflicts with manual.", src="maker")
        self.assertNotIn("37", self.html.model_summary(self.model, None, {"weight_lb": doubtful}, [], [], [], []))

    def test_citation_only_runtime_does_not_displace_a_capacity(self):
        specs = {"weight_lb": dict(v=7, src="maker"),
                 "runtime_min": dict(v=37, src="maker", note="Running time as printed."),
                 "dust_cup_capacity": dict(v=0.8, src="maker", note="Capacity beside the dust cup in the parts diagram.")}
        lead = self.html.model_summary(dict(self.model, tier="B"), None, specs, [], [], [], [])
        self.assertIn("0.8", lead)
        self.assertNotIn("37", lead)
        del specs["weight_lb"]
        lead = self.html.model_summary(dict(self.model, tier="B"), None, specs, [], [], [], [])
        self.assertIn("37", lead)

    def test_weight_units_and_source_notes(self):
        weight = {"v": 9, "unit": "lb", "src": "manual", "note": "Weight printed on this row."}
        other = {"v": 4, "unit": "kg", "src": "manual", "note": "Without accessories."}
        body = self.html.spec_table({"weight_kg": other, "weight_lb": weight})
        self.assertEqual(body.count("<th>Weight</th>"), 1)
        self.assertIn("lb", body)
        self.assertIn("kg", body)
        self.assertIn("Without accessories.", body)
        self.assertNotIn("printed on this row", body)
        self.assertTrue(any("printed on this row" in s for s in self.html._ref_notes))
        body = self.html.spec_table({"runtime_min": dict(weight, note="as printed on the product feature line (no mode given)")})
        self.assertNotIn("feature line", body)
        for note, visible in (("To the max fill line.", "max fill line"), ("maximum, in Quiet mode (as printed)", "Quiet mode")):
            self.assertIn(visible, self.html.spec_table({"runtime_min": dict(weight, note=note)}))

    def test_same_reference_text_in_table_and_intro(self):
        claim = dict(v="23", loc="line 18", src="maker", method="spec_table", quote="23 min", retrieved="2026-12-31")
        self.html._ref_notes = []
        both = self.html.inline_claim(claim) + self.html.claim(claim)
        self.assertEqual(self.html._ref_notes[0], self.html._ref_notes[1])
        self.assertIn("2026-12-31", self.html._ref_notes[0])
        self.assertIn("23 min", self.html._ref_notes[0])

    def test_empty_variant_and_attachment_columns(self):
        table = self.html.variants_table([dict(label="Blue", color={"v": "Blue"})])
        self.assertIn("Color", table)
        for name in ("Label", "EAN", "Number"):
            self.assertNotIn(name, table)
        self.assertIn("Label", self.html.variants_table([dict(label="Kit", color={"v": "Blue"})]))
        table = self.html.attachments_table([dict(name="Brush", standard=False)])
        self.assertNotIn("Part number", table)
        self.assertIn("<td>no</td>", table)

    def test_same_filter_in_parts_and_supplies(self):
        c = dict(v="SF-HA 30", src="manual")
        p = dict(category="filter", part_number=c)
        other = dict(p, part_number=dict(c, src="another"))
        rest = [other, dict(p, notes="Only for model B"), dict(p, category="tool")]
        self.assertEqual(self.html.distinct_parts([p] + rest, [dict(kind="filter", part_number=c)]), rest)

    def test_repeated_catalogue_evidence(self):
        sku = dict(v="12345", loc="store record 8", src="store")
        listing = dict(name="Filter", url="https://example.org/", part_number=sku)
        fit = dict(match=dict(quote="Fits ABC", src="store"))
        entry = [dict(part_number=dict(sku, loc="store record 8, fit list"))]
        self.assertTrue(self.html.already_listed(entry, listing, fit))
        for other in (dict(sku, v="12345A"), dict(sku, loc="store record 80"), dict(sku, loc="line 4")):
            self.assertFalse(self.html.already_listed(entry, dict(listing, part_number=other), fit))
        named = [dict(replacement_name=dict(sku, v="Filter"))]
        self.assertTrue(self.html.already_listed(named, dict(name="Filter"), fit))
        self.assertFalse(self.html.already_listed(named, dict(name="Filter kit"), fit))
        self.assertFalse(self.html.already_listed(named, dict(name="Filter"), dict(match=dict(src="other"))))

    def test_window_grip_is_distinct_from_pickup(self):
        specs = self.model["specs"]
        summary = self.html.model_summary(self.model, None, specs, [], [], [], [])
        self.assertIn("is a window cleaning robot", summary)
        self.assertNotIn("vacuum cleaner", summary)
        self.assertIn("lab maximum", summary)
        self.assertIn("holds the robot to the glass", summary)
        self.assertNotIn("suction_pa", specs)
        label = spec_label("window_grip_lab_max_pa")
        self.assertNotEqual(label, spec_label("suction_pa"))
        self.assertIn("Window grip", label)
        self.assertIn(label, self.html.spec_table(specs))

    def test_window_lab_results_keep_bounds_in_tables_and_comparisons(self):
        specs = self.model["specs"]
        table = self.html.spec_table(specs)
        lead = self.html.model_summary(self.model, None, specs, [], [], [], [])
        self.html.wiki.update(models={self.model["id"]: self.model}, families={})
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.html, "write"):
            self.html.out = Path(tmp)
            self.html.compare_page()
            js = (self.html.out / "compare-data.js").read_text()
            data, _ = json.JSONDecoder().raw_decode(js.split("=", 1)[1])
        row = data[self.model["id"]]
        self.assertEqual(row["region"], "HK")
        for field, value in (("window_area_per_fill_lab", "up to 30㎡"),
                             ("edge_sensor_response_lab", "as little as 0.02 seconds")):
            label = spec_label(field)
            self.assertIn("lab tests", label)
            self.assertIn(value, specs[field]["quote"])
            self.assertIn(value, table)
            self.assertNotIn(value, lead)
            self.assertEqual(row["sp"][label][0], value)

    def test_spoken_updates_and_region_are_separate_from_controls_and_specs(self):
        robots = {}
        for ident in ("ecovacs-winbot-w2-pro-omni", "ecovacs-winbot-w3-omni"):
            robots[ident] = yaml.safe_load((ROOT / f"data/models/ecovacs/{ident}.yaml").read_text())
        # An absent region on one page must stay unknown when paired with the other.
        robots["ecovacs-winbot-w3-omni"].pop("region")
        self.html.wiki.update(models=robots, families={})
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.html, "write") as write:
            self.html.out = Path(tmp)
            self.html.compare_page()
            self.assertIn("row('Region'", write.call_args.args[2])
            js = (self.html.out / "compare-data.js").read_text()
            data, _ = json.JSONDecoder().raw_decode(js.split("=", 1)[1])
        self.assertEqual(data["ecovacs-winbot-w2-pro-omni"]["region"], "US")
        self.assertNotIn("region", data["ecovacs-winbot-w3-omni"])
        for model in robots.values():
            fields = data[model["id"]]["sp"]
            self.assertNotIn("Region", fields)
            self.assertEqual(fields["Spoken status updates"][0], "more than 11 languages")
            self.assertEqual(fields["Control method"][0], model["specs"]["control_method"]["v"])

    def test_robot_identity_alone_does_not_imply_vacuum_pickup(self):
        for ident in ("ecovacs-winbot-w2-pro-omni", "ecovacs-winbot-w3-omni"):
            model = yaml.safe_load((ROOT / f"data/models/ecovacs/{ident}.yaml").read_text())
            with self.subTest(model=ident):
                self.assertEqual(self.html.model_kind_phrase(model, [], model.get("specs")), "cleaning robot")
        robot = {"type": "robot", "type_basis": {"v": "Robot", "quote": "The ZX9 robot vacuum"}}
        self.assertEqual(self.html.model_kind_phrase(robot, [], {}), "robot vacuum cleaner")
        robot["type_basis"]["quote"] = "The ZX9 robot"
        self.assertEqual(self.html.model_kind_phrase(robot, [], {"battery": {"v": "14V"}}), "cleaning robot")
        self.assertEqual(self.html.model_kind_phrase(robot, [], {"dust_cup_capacity": {"v": "1L"}}), "robot vacuum cleaner")
        robot["subtype"] = "robot_vacuum"
        self.assertEqual(self.html.model_kind_phrase(robot, [], {}), "robot vacuum cleaner")

    def test_non_headline_specs_link_to_the_specification_table(self):
        for ident in ("ecovacs-winbot-w3-omni",):
            model = yaml.safe_load((ROOT / f"data/models/ecovacs/{ident}.yaml").read_text())
            with self.subTest(model=ident):
                summary = self.html.model_summary(model, None, model["specs"], [], [], [], [])
                self.assertIn('href="#specs"', summary)
                self.assertNotIn("No specifications have been added", summary)
                self.assertNotIn("vacuum cleaner", summary)

    def test_w3_obstacle_avoidance_does_not_imply_mapping(self):
        model = yaml.safe_load((ROOT / "data/models/ecovacs/ecovacs-winbot-w3-omni.yaml").read_text())
        claim = model["specs"]["obstacle_avoidance"]
        self.assertEqual(claim["v"], "WIN-SLAM 5.0")
        self.assertIn("avoid obstacles", claim["quote"])
        self.assertNotIn("mapping", model["specs"])
        self.assertIn("Obstacle avoidance", self.html.spec_table(model["specs"]))

    def test_shared_category_includes_window_robots(self):
        self.assertEqual(type_label(self.model["type"]), "Cleaning robots")

    def test_qualified_runtime_stays_in_the_table_and_empty_specs_stay_empty(self):
        def lead(specs):
            return self.html.model_summary(self.model, None, specs, [], [], [], [])

        summary = lead({"runtime_min": {"v": 135, "note": "Only in a specific mode"}})
        self.assertIn('href="#specs"', summary)
        self.assertNotIn("135", summary)
        for specs in (None, {}, {"dock": None}):
            with self.subTest(specs=specs):
                self.assertNotIn('href="#specs"', lead(specs))
                self.assertIn("No specifications have been added to this page", lead(specs))
                self.assertNotIn("cited source", lead(specs))

    def test_empty_spec_summary_does_not_claim_the_manufacturer_omits_specs(self):
        model = dict(self.model, sources=["manufacturer"])
        summary = self.html.model_summary(model, None, {}, [], [], [{"issue": "Example"}], [])
        self.assertIn("This page also covers troubleshooting.", summary)
        self.assertNotIn("cited source", summary)

    def test_listed_attributes_are_distinct_from_empty_and_verified_specs(self):
        model = dict(self.model, listed_attributes=[{"label": "Motor", "value": "700 W"}])
        summary = self.html.model_summary(model, None, {}, [], [], [], [])
        self.assertIn('<a href="#specs">attributes listed by the manufacturer</a>', summary)
        self.assertNotIn("No specifications", summary)
        self.assertNotIn("700 W", summary)
        with_specs = self.html.model_summary(model, None, {"dock": {"v": "Yes"}}, [], [], [], [])
        self.assertIn('<a href="#specs">specifications</a>', with_specs)
        self.assertNotIn("attributes listed", with_specs)

    def test_small_catalog_counts(self):
        self.assertEqual(count_label(1, "brand"), "1 brand")
        self.assertEqual(count_label(2, "model page"), "2 model pages")
        self.assertEqual(count_label(1, "known model number"), "1 known model number")
        self.assertEqual(count_label(0, "family", "families"), "0 families")

    def test_comparisons_distinguish_absent_from_negative(self):
        specs = {"mopping": {"v": False}, "blower": {"v": True}, "runtime_min": {"v": 0, "unit": "min"},
                 "dock": None, "mapping": {"v": "False"}}
        model = dict(id="example", name="Example", brand="example", type="robot", specs=specs)
        self.html.wiki.update(models={"example": model}, families={})
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.html, "write"):
            self.html.out = Path(tmp)
            self.html.compare_page()
            js = (self.html.out / "compare-data.js").read_text()
            data, _ = json.JSONDecoder().raw_decode(js.split("=", 1)[1])
        shown = data["example"]["sp"]
        self.assertNotIn(spec_label("dock"), shown)
        self.assertIsNone(features._sv(None))
        for key, text in (("mopping", "No"), ("blower", "Yes"), ("runtime_min", "0 min"), ("mapping", "False")):
            self.assertEqual(shown[spec_label(key)][0], text)
            self.assertEqual(features._sv(specs[key]), text.lower())

    def test_inlet_and_carpet_detection_do_not_imply_performance(self):
        model = yaml.safe_load((ROOT / "data/models/lefant/lefant-m330-pro.yaml").read_text())
        table = self.html.spec_table(model["specs"])
        self.assertIn("brushless suction port", table)
        self.assertIn("automatic carpet detection", table)
        self.assertNotIn("zero clogging", table.lower())
        self.assertNotIn("mop lift", table.lower())
        self.assertNotIn("HEPA", table)
        self.assertEqual(model["consumables"][0]["standard_fit"]["v"], "HEPA filter")

    def test_robot_body_height_and_full_dimensions_stay_separate(self):
        c10 = yaml.safe_load((ROOT / "data/models/eufy/eufy-auto-empty-c10.yaml").read_text())
        height = spec_label("robot_body_height_mm")
        dimensions = spec_label("dimensions")
        self.assertEqual(height, "Robot body height")
        self.assertIn(height, self.html.spec_table(self.model["specs"]))
        self.html.wiki.update(models={m["id"]: m for m in (self.model, c10)}, families={})
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.html, "write") as write:
            self.html.out = Path(tmp)
            self.html.compare_page()
            self.assertIn("A dash means this wiki page has no value recorded for that field.", write.call_args.args[2])
            js = (self.html.out / "compare-data.js").read_text()
            data, _ = json.JSONDecoder().raw_decode(js.split("=", 1)[1])
        robot = data[self.model["id"]]["sp"]
        self.assertEqual(robot[height][0], "55 mm")
        self.assertNotIn(dimensions, robot)
        self.assertEqual(data[c10["id"]]["sp"][dimensions][0], "325.3*323*72 mm")

    def test_obstacle_avoidance_is_independent_of_mapping(self):
        e35 = yaml.safe_load((ROOT / "data/models/eufy/eufy-omni-e35.yaml").read_text())
        specs = e35["specs"]
        system = specs["obstacle_avoidance"]
        self.assertIn(system["v"], system["quote"])
        self.assertIn(system["src"], e35["sources"])
        self.assertNotEqual(system["loc"], specs["mapping"]["loc"])
        self.assertIn("Obstacle avoidance", self.html.spec_table(specs))
        other = dict(id="other", name="Other", brand="eufy", type="robot",
                     specs={"mapping": {"v": "LiDAR"}})
        self.html.wiki.update(models={e35["id"]: e35, "other": other}, families={})
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.html, "write"):
            self.html.out = Path(tmp)
            self.html.compare_page()
            js = (self.html.out / "compare-data.js").read_text()
            rows, _ = json.JSONDecoder().raw_decode(js.split("=", 1)[1])
        fields = rows[e35["id"]]["sp"]
        self.assertEqual(fields["Obstacle avoidance"][0], "AI-See™ 3.0")
        self.assertEqual(fields["Mapping"][0], "LiDAR navigation")
        self.assertNotIn("Obstacle avoidance", rows["other"]["sp"])

    def test_brush_features_keep_the_manufacturer_design_in_comparisons(self):
        expected = {
            "eufy-auto-empty-c10": "edge expansion brush",
            "eufy-robot-vacuum-omni-e25": "DuoSpiral brushes",
            "roborock-q10-s5-plus": "Dual Anti-Tangle System",
        }
        robots = {}
        for ident in expected:
            brand = ident.split("-")[0]
            robots[ident] = yaml.safe_load((ROOT / f"data/models/{brand}/{ident}.yaml").read_text())
        self.html.wiki.update(models=robots, families={})
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.html, "write"):
            self.html.out = Path(tmp)
            self.html.compare_page()
            js = (self.html.out / "compare-data.js").read_text()
            data, _ = json.JSONDecoder().raw_decode(js.split("=", 1)[1])
        for ident, design in expected.items():
            with self.subTest(ident=ident):
                specs = robots[ident]["specs"]
                self.assertIn(design, specs["robot_brush_features"]["quote"])
                self.assertIn(design, self.html.spec_table(specs))
                self.assertEqual(data[ident]["sp"]["Brush features"], [design, ""])

    def test_explicit_boolean_claims_read_as_answers(self):
        model = yaml.safe_load((ROOT / "data/models/ilife/ilife-v2.yaml").read_text())
        claim = model["specs"]["mopping"]
        self.assertIs(claim["v"], False)
        self.assertIn('<span class="val">No</span>', self.html.spec_table(model["specs"]))
        self.assertIn(claim["quote"], "".join(self.html._ref_notes))
        self.assertIn("empty", self.html.claim(None))
        for value, display in ((True, "Yes"), (False, "No"), (0, "0"), (1, "1"),
                               ("True", "True"), ("False", "False"), ("<x>", "&lt;x&gt;")):
            with self.subTest(value=value):
                item = {"v": value}
                for render in (self.html.claim, self.html.inline_claim):
                    self.assertIn(f'<span class="val">{display}</span>', render(item))
        self.assertIs(claim["v"], False)

    def test_wifi_band_preserves_restrictions_separately_from_app_control(self):
        bands = {"roborock-qrevo-2-pro": "Only 2.4 GHz",
                 "roborock-qrevo-curv-2-flow-roller-mop": "Only 2.4 GHz",
                 "tikom-g8000-max": "only supports 2.4GHz Wi-Fi",
                 "ilife-a30s": "2.4G WiFi"}
        models = {}
        for ident, band in bands.items():
            brand = ident.split("-", 1)[0]
            model = yaml.safe_load((ROOT / f"data/models/{brand}/{ident}.yaml").read_text())
            models[ident] = model
            claim = model["specs"]["wifi_band"]
            self.assertIn(band, claim["quote"])
            self.assertIn(claim["src"], model["sources"])
            self.assertIn("Wi-Fi band", self.html.spec_table(model["specs"]))
        models["other"] = dict(id="other", name="Other", brand="tikom", type="robot",
                               specs={"control_method": {"v": "Tuya Smart App"}})
        self.html.wiki.update(models=models, families={})
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.html, "write"):
            self.html.out = Path(tmp)
            self.html.compare_page()
            js = (self.html.out / "compare-data.js").read_text()
            rows, _ = json.JSONDecoder().raw_decode(js.split("=", 1)[1])
        for ident, band in bands.items():
            self.assertEqual(rows[ident]["sp"]["Wi-Fi band"][0], band)
        self.assertEqual(rows["ilife-a30s"]["sp"]["Control method"][0], "App/Alexa/Remote Control")
        self.assertNotIn("Wi-Fi band", rows["other"]["sp"])

    def test_control_method_is_sourced_independently_of_mapping_and_dock(self):
        models = {}
        for ident, method in (("ilife-v2", "remote"), ("ilife-a30pro", "ILIFECLEAN app")):
            model = yaml.safe_load((ROOT / f"data/models/ilife/{ident}.yaml").read_text())
            models[ident] = model
            control = model["specs"]["control_method"]
            self.assertEqual(control["v"], method)
            self.assertIn(method, control["quote"])
            self.assertIn(control["src"], model["sources"])
            self.assertIn("Control method", self.html.spec_table(model["specs"]))
        models["other"] = dict(id="other", name="Other", brand="ilife", type="robot",
                               specs={"dock": {"v": "charging dock"}, "mapping": {"v": "LiDAR"}})
        self.html.wiki.update(models=models, families={})
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.html, "write"):
            self.html.out = Path(tmp)
            self.html.compare_page()
            js = (self.html.out / "compare-data.js").read_text()
            rows, _ = json.JSONDecoder().raw_decode(js.split("=", 1)[1])
        self.assertEqual(rows["ilife-v2"]["sp"]["Control method"][0], "remote")
        self.assertEqual(rows["ilife-v2"]["sp"]["Bin capacity"][0], "300 mL")
        self.assertEqual(rows["ilife-a30pro"]["sp"]["Control method"][0], "ILIFECLEAN app")
        self.assertNotIn("Control method", rows["other"]["sp"])

    def test_floor_robots_retain_their_descriptions(self):
        robot = {"type": "robot"}
        self.assertEqual(self.html.model_kind_phrase(robot, [], {}), "robot vacuum cleaner")
        robot["subtype"] = "robot_vacuum_mop"
        self.assertEqual(self.html.model_kind_phrase(robot, [], {}), "robot vacuum and mop")

    def test_claim_display_preserves_numbers_and_literal_strings(self):
        for value, text in ((True, "Yes"), (False, "No"), (0, "0"), ("False", "False")):
            with self.subTest(value=value):
                for render in (self.html.claim, self.html.inline_claim):
                    self.assertIn(f'<span class="val">{text}</span>', render({"v": value}))

    def test_listed_replacement_is_distinct_from_factory_fit_and_part_number(self):
        page = Html(dict(models={}, known={}, recalls={}, part_listings={}, unrendered=[]), ROOT)
        replacement = dict(kind="filter", name="Cup filter",
                           replacement_name=dict(v="A & B filter", src="maker", loc="line 12", conf="high"))
        old = dict(kind="filter", name="Exhaust", standard_fit=dict(v="Foam", src="manual", loc="p.1"))
        for public in (False, True):
            with patch.object(features, "PUBLIC", public):
                section = page.consumables_table("models/example.html", [replacement])
                self.assertIn("Listed replacement", section)
                self.assertIn("A &amp; B filter", section)
                self.assertIn("maker", section)
                self.assertNotIn("Part number", section)
                self.assertNotIn("Standard fit", section)
                self.assertNotIn("Listed replacement", page.consumables_table("models/example.html", [old]))
                both = page.consumables_table("models/example.html", [old, replacement])
                self.assertIn("Standard fit", both)
                self.assertIn("Listed replacement", both)

    def test_a_part_sold_by_name_shows_its_listing(self):
        page = Html(dict(models={}, known={}, recalls={}, part_listings={}, unrendered=[]), ROOT)
        named = dict(name="Main brush", category="brush_roll", replacement_name=dict(v="Main Brush for Q10 S5 & X5", src="maker", loc="line 12", conf="high"))
        numbered = dict(name="Battery", category="battery", part_number=dict(v="B-12", src="maker", loc="line 9", conf="high"))
        section = page.parts_table([named])
        self.assertIn("Listed replacement", section)
        self.assertIn("Main Brush for Q10 S5 &amp; X5", section)
        self.assertNotIn("Listed replacement", page.parts_table([numbered]))
        both = page.parts_table([named, numbered])
        self.assertIn("B-12", both)
        self.assertIn("Main Brush for Q10 S5 &amp; X5", both)


if __name__ == "__main__":
    unittest.main()
