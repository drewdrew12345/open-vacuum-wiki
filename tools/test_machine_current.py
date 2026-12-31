"""Check appliance ratings and model-specific labels in the spec table and comparison tool."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "site"))
from build import Html, spec_label


class MachineCurrentTests(unittest.TestCase):
    def test_canister_suction_control_is_separate_from_reach_and_power(self):
        self.assert_machine_fields({
            "miele-classic-c1-pure-suction-powerline-sban0": {
                "Suction control": "6-stage rotary selector", "Park system for storage": "on one side",
            },
            "miele-classic-c1-turbo-team-powerline-sban0": {
                "Suction control": "6-stage rotary selector", "Park system for storage": "on one side",
            },
            "miele-classic-c1-cat-and-dog-powerline-sbbn0": {
                "Suction control": "6-stage rotary selector", "Park system for storage": "on one side",
                "Suction wand": "Electro telescopic wand",
            },
            "miele-complete-c3-marin-powerline-sgje0": {
                "Suction control": "+/- footswitches", "Suction wand": "Electro telescopic wand",
            },
        }, excluded={"Suction levels", "Maximum suction"})
        self.assert_machine_fields({
            "miele-complete-c3-calima-powerline-sgfe0": {
                "Suction control": "+/- footswitches",
                "Park system for storage": "on both sides",
                "Operating radius": "36 ft",
                "Cord length": "24 ft",
                "Bag capacity": "4.8 qt (US)",
                "Filtration": "HEPA AirClean filter",
            },
        }, excluded={"Suction levels", "Maximum suction"})

    def test_robot_filter_and_sensor_labels_match_the_manuals(self):
        qrevo = {
            "Drop detection": "Cliff Sensors", "Carpet detection": "Carpet Sensor",
            "Filter types": "washable filter",
        }
        self.assert_machine_fields({
            "roborock-qrevo-2-pro": qrevo,
            "roborock-qrevo-curv-2-flow-roller-mop": qrevo,
            "roborock-saros-20": {
                "Drop detection": "cliff sensors", "Carpet detection": "carpet sensor",
                "Filter types": "washable filter",
            },
        }, excluded={"Fall prevention", "Automatic mop lifting"})

    def test_wet_floor_specs_separate_ed12_and_pro(self):
        self.assert_machine_fields({
            "jonr-ed12": {"Corded or cordless": "Cordless"},
            "jonr-ed12-pro": {"Suction": "15,000 Pa", "Self-cleaning": "Yes"},
            "ultenic-ac1-elite": {
                "What it picks up": "liquids, dust, and solid debris",
                "Combined cleaning": "vacuuming and mopping in one go",
            },
        })

    def test_grandstorm_rating_is_distinct_from_sealed_pressure(self):
        self.assert_machine_fields({
            "giraffe-tools-grandstorm-retractable": {
                "Rated suction": "20 kPa", "Mounting": "wall-mounted",
                "Hose design": "retractable hose", "Hose length": "30 ft",
            },
        }, excluded={"Sealed pressure", "Suction in low gear"})

    def test_d800_keeps_spray_settings_and_roller_force_separate(self):
        self.assert_machine_fields({
            "uwant-d800": {
                "Suction": "25,000 Pa", "Downward force": "32 N", "Self-cleaning": "Yes",
                "Roller spray holes": "32", "Water level settings": "3", "Runtime": "up to 50 min",
            },
        })

    def test_j300_dust_cups_and_sensor_do_not_establish_capacity_or_suction(self):
        self.assert_machine_fields({
            "jigoo-j300": {
                "Dust cup design": "dual dust cup", "Mattress vacuum sensor": "dust mite sensor",
            },
        }, excluded={"Dust cup capacity", "Rated suction", "Maximum suction", "Suction"})

    def test_dustpan_capacity_bound_is_distinct_from_nominal_capacity(self):
        self.assert_machine_fields({
            "airthereal-t1": {"Nominal dustpan capacity": "7 L"},
            "airthereal-arcvac": {"Dry pickup examples": "hair or litter",
                                   "Minimum stated dustpan capacity": "4 L", "Cord length": "8.2 ft"},
        })

    def test_comparisons_keep_suction_ratings_inlets_and_navigation_distinct(self):
        self.assert_machine_fields({
            "fanttik-slim-v8-apex": {
                "Maximum suction": "19 kPa",
                "Runtime": "13–40 minutes",
                "Handheld functions": "Vacuum, blower, inflator and pump",
            },
            "fanttik-v8-mate": {"Suction in low gear": "9 kPa"},
            "jigoo-j300": {"Suction inlet width": "205 mm"},
            "lefant-m210": {"Automatic path adjustment": "FreeMove2.0"},
        }, excluded={"Rated suction", "Mapping", "Cleaning width"})

    def test_specialty_specs_keep_temperature_mode_and_machine_scope(self):
        models = {}
        for key in ("jigoo-j300", "fanttik-v8-mate", "airthereal-arcvac", "airthereal-t1"):
            path = ROOT / "data/models" / key.split("-")[0] / (key + ".yaml")
            models[key] = yaml.safe_load(path.read_text())
        expected = {
            "jigoo-j300": {"Heated airflow temperature": "55 °C", "Light source": "UV-C light",
                           "Ultrasound": "ultrasonic technology"},
            "fanttik-v8-mate": {"Suction in low gear": "9 kPa"},
            "airthereal-t1": {"Nominal dustpan capacity": "7 L"},
            "airthereal-arcvac": {"Dry pickup examples": "hair or litter",
                                   "Minimum stated dustpan capacity": "4 L", "Cord length": "8.2 ft"},
        }
        wiki = dict(unrendered=[], part_listings={}, known={}, recalls={}, models=models,
                    families={}, brands=["jigoo", "fanttik", "airthereal"])
        with tempfile.TemporaryDirectory() as tmp:
            page = Html(wiki, Path(tmp))
            page._ref_notes = []
            with patch.object(page, "write"):
                page.compare_page()
            script = (page.out / "compare-data.js").read_text()
            data = json.loads(script.split("=", 1)[1].strip().rstrip(";"))
            for key, fields in expected.items():
                table = page.spec_table(models[key]["specs"])
                for label, value in fields.items():
                    self.assertIn(label, table)
                    self.assertEqual(data[key]["sp"][label][0], value)
        self.assertNotIn("Suction", data["fanttik-v8-mate"]["sp"])
        self.assertNotIn("Nominal dustpan capacity", data["airthereal-arcvac"]["sp"])
        self.assertNotIn("Dry pickup examples", data["airthereal-t1"]["sp"])
        self.assertNotIn("Minimum stated dustpan capacity", data["airthereal-t1"]["sp"])
        self.assertNotIn("Cord length", data["airthereal-t1"]["sp"])
        bound = models["airthereal-arcvac"]["specs"]["dustpan_capacity_min_l"]
        self.assertIn("4 liters or more", bound["quote"])
        self.assertEqual(models["airthereal-arcvac"]["years"]["v"], "2026")
        self.assertNotIn("years", models["airthereal-t1"])

    def test_vacmaster_1101_hoses_and_full_tank_instructions(self):
        vacs = {"vacmaster-vf408b": ("4 gal", "powerhead"),
                "vacmaster-voc812sf": ("8 gal", "drain cap")}
        self.assert_machine_fields({
            key: {"Hose diameter": "1-7/8 in", "Tank capacity": capacity}
            for key, (capacity, _) in vacs.items()
        }, excluded={"Hose length"})
        for key, (_, component) in vacs.items():
            model = yaml.safe_load((ROOT / "data/models/vacmaster" / f"{key}.yaml").read_text())
            self.assertIn("1101", model["model_number"]["quote"])
            fix = model["issues"][0]["causes"][0]["fix"]
            self.assertLess(fix.index("unplug"), fix.index(component))
            self.assertIn("air-dry", model["maintenance"][0]["steps"][-1])

    def test_window_robots_keep_cleaning_modes_and_connections_separate(self):
        self.assert_machine_fields({
            "ecovacs-winbot-w2-pro-omni": {
                "Window protection system": "12-stage protection system",
                "Window edge cleaning": "along-the-edge cleaning mode",
                "Control method": "control panel",
            },
            "ecovacs-winbot-w3-omni": {
                "Window protection system": "12-stage protection system",
                "Direct connection": "Bluetooth/Wi-Fi",
                "Control method": "ECOVACS HOME APP",
            },
        })

    def test_manual_features_preserve_plug_description_and_machine_scope(self):
        self.assert_machine_fields({
            "mcculloch-mc1275": {
                "Power plug": "grounded (3-prong) electrical plug",
                "Steam readiness indicator": "Steam Ready Light",
                "Steam button lock": "Steam Lock Switch",
                "Accessory storage": "Storage Compartment",
            },
            "rugdoctor-93390": {
                "Power plug": "grounding plug",
                "Initial assembly": "no assembly required",
                "Hose design": "flexible hose",
                "Clean tank": "1/2 gal",
            },
        })

    def test_upright_design_features_stay_with_the_correct_machine(self):
        expected = {
            "sanitaire-sc886g": {"Hood": "chrome hood", "Brush roll design": "replaceable bristle strips",
                                "Handle": "looped handle", "Cord design": "pigtail cord"},
            "simplicity-s20ezm": {"Handle": "two positions", "Edge cleaning side": "right side",
                                  "Floor and baseboard protection": "Rubber wheels and bumper guard"},
        }
        self.assert_machine_fields(expected)

    def test_e25_runtime_keeps_each_mode_and_its_conditions(self):
        self.assert_machine_fields({
            "eufy-robot-vacuum-omni-e25": {
                "Mopping": "roller mop",
                "Mop cleaning": "HydroJet Deep Cleaning",
                "Vacuum-only runtime on wood or tile": "approximately 124 to 218 min",
                "Vacuum and mop runtime at standard water output": "approximately 114 to 145 min",
            },
        }, excluded={"Runtime"})

    def test_wet_floor_cleaner_features_and_coverage_bound(self):
        self.assert_machine_fields({
            "roborock-dyad-air": {
                "Automatic adjustments by dirt level": "cleaning power and water flow",
                "Dirt indicator": "on-screen LED indicator",
                "Cleaning area per charge": "up to 3875 sq ft",
            },
            "ultenic-ac1-elite": {
                "Voice notifications": "device status, active mode, or maintenance requirements",
            },
        })

    def test_robot_settings_and_wet_cleaner_capabilities_stay_separate(self):
        self.assert_machine_fields({
            "ilife-v2": {"Scheduled cleaning": "Yes", "Cleaning modes": "four cleaning modes", "Runtime": "120 min"},
            "eufy-omni-e35": {"Suction levels": "Quiet, Turbo, and Max", "Runtime": "188 min"},
            "roborock-dyad-air": {"Combined cleaning": "wet and dry messes in a single sweep"},
            "uwant-d800": {
                "Suction": "25,000 Pa", "Downward force": "32 N", "Self-cleaning": "Yes",
                "Roller spray holes": "32", "Water level settings": "3", "Runtime": "up to 50 min",
            },
        })

    def test_tikom_rug_advice_and_doorway_limits_stay_separate(self):
        self.assert_machine_fields({
            "tikom-g8000-max": {
                "Avoid high-pile rugs thicker than": "16 mm", "Robot body height": "78 mm",
            },
            "tikom-l8000-pro": {
                "Avoid high-pile rugs thicker than": "20 mm", "Robot body height": "93.62 mm",
                "Threshold crossing (up to)": "15 mm",
            },
        })

    def test_tikom_robot_size_and_full_charge_are_model_specific(self):
        self.assert_machine_fields({
            "tikom-g8000-max": {
                "Robot body diameter": "12.69 in", "Robot body height": "78 mm",
                "Charge time": "6-6.5 h", "Mapping": "Gyroscope", "Room selection on map": "No",
            },
            "tikom-l8000-pro": {
                "Robot body diameter": "12.73 in", "Robot body height": "93.62 mm",
                "Charge time": "6 to 6.5 h", "Mapping": "Laser Lidar", "Room selection on map": "Yes",
            },
        })

    def test_tikom_water_tanks_are_separate_from_dust_bins(self):
        self.assert_machine_fields({
            key: {"Water tank": "300 ml", "Bin capacity": "450 ml"}
            for key in ("tikom-g8000-max", "tikom-l8000-pro")
        })

    def test_tikom_scheduling_is_distinct_from_room_selection(self):
        self.assert_machine_fields({
            "tikom-g8000-max": {"Scheduled cleaning": "Yes", "Room selection on map": "No"},
            "tikom-l8000-pro": {"Scheduled cleaning": "Yes", "Room selection on map": "Yes",
                                "Suction levels": "Eco / Standard / Max", "Maximum virtual walls": "20"},
        }, excluded={"Runtime"})

    def test_spot_cleaner_rating_in_specs_and_comparisons(self):
        model = yaml.safe_load((ROOT / "data/models/rugdoctor/rugdoctor-93390.yaml").read_text())
        specs = model["specs"]
        self.assertEqual((specs["rated_current_a"]["v"], specs["rated_current_a"]["unit"]), (10, "A"))
        self.assertIn("Machine rated at 10 amps", specs["rated_current_a"]["quote"])
        self.assertNotIn("motor_current_a", specs)
        self.assertNotIn("motor_power_w", specs)
        wiki = dict(unrendered=[], part_listings={}, known={}, recalls={}, models={model["id"]: model},
                    families={}, brands=["rugdoctor"])
        with tempfile.TemporaryDirectory() as tmp:
            page = Html(wiki, Path(tmp))
            page._ref_notes = []
            table = page.spec_table(specs)
            self.assertIn("Machine current rating", table)
            self.assertNotIn(spec_label("motor_current_a"), table)
            with patch.object(page, "write"):
                page.compare_page()
            script = (page.out / "compare-data.js").read_text()
            data = json.loads(script.split("=", 1)[1].strip().rstrip(";"))
        fields = data[model["id"]]["sp"]
        self.assertEqual(fields["Machine current rating"][0], "10 A")
        self.assertNotIn(spec_label("motor_current_a"), fields)
        self.assertNotIn(spec_label("motor_power_w"), fields)

    def assert_machine_fields(self, expected, excluded=()):
        models = {}
        for key in expected:
            path, = (ROOT / "data/models").glob(f"*/{key}.yaml")
            models[key] = yaml.safe_load(path.read_text())
        wiki = dict(unrendered=[], part_listings={}, known={}, recalls={}, models=models,
                    families={}, brands=sorted({m["brand"] for m in models.values()}))
        with tempfile.TemporaryDirectory() as tmp:
            page = Html(wiki, Path(tmp))
            page._ref_notes = []
            with patch.object(page, "write"):
                page.compare_page()
            script = (page.out / "compare-data.js").read_text()
            data = json.loads(script.split("=", 1)[1].strip().rstrip(";"))
            for key, fields in expected.items():
                table = BeautifulSoup(page.spec_table(models[key]["specs"]), "html.parser")
                rows = {row.th.get_text(strip=True): " ".join(row.select_one(".val").stripped_strings)
                        for row in table.select("tbody tr")}
                for label, value in fields.items():
                    self.assertEqual(rows[label], value)
                    self.assertEqual(data[key]["sp"][label][0], value)
                for label in excluded:
                    self.assertNotIn(label, rows)
                    self.assertNotIn(label, data[key]["sp"])
                for other in set(expected) - {key}:
                    for absent in expected[other].keys() - fields.keys():
                        self.assertNotIn(absent, rows)
                        self.assertNotIn(absent, data[key]["sp"])

if __name__ == "__main__":
    unittest.main()
