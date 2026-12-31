"""Keep supported Wi-Fi bands and control methods independent in robot comparisons."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "site"))
from build import Html


class RobotConnectivityTests(unittest.TestCase):
    def setUp(self):
        self.models = {}
        for name in ("qrevo-2-pro", "qrevo-curv-2-flow-roller-mop", "saros-20"):
            path = ROOT / f"data/models/roborock/roborock-{name}.yaml"
            model = yaml.safe_load(path.read_text())
            self.models[model["id"]] = model
        self.html = Html(dict(models=self.models, families={}, unrendered=[], part_listings={},
                              known={}, recalls={}, brands=["roborock"]), ROOT)
        self.html._ref_notes = []

    def test_model_tables_preserve_the_quoted_band_and_control(self):
        for name, field, label, value in (
            ("qrevo-2-pro", "wifi_band", "Wi-Fi band", "Only 2.4 GHz"),
            ("qrevo-curv-2-flow-roller-mop", "wifi_band", "Wi-Fi band", "Only 2.4 GHz"),
            ("qrevo-2-pro", "control_method", "Control method", "app"),
            ("qrevo-curv-2-flow-roller-mop", "control_method", "Control method", "app"),
            ("saros-20", "control_method", "Control method", "app"),
        ):
            with self.subTest(name=name, field=field):
                model = self.models["roborock-" + name]
                claim = model["specs"][field]
                self.assertEqual(claim["v"], value)
                self.assertIn(value, claim["quote"])
                self.assertIn(claim["src"], model["sources"])
                table = self.html.spec_table({field: claim})
                self.assertIn(label, table)
                self.assertIn(value, table)

    def test_comparison_does_not_infer_control_or_wifi(self):
        # Leave one field out of each fixture even if a later manual documents both.
        self.models["roborock-saros-20"]["specs"].pop("wifi_band", None)
        self.models["roborock-qrevo-curv-2-flow-roller-mop"]["specs"].pop("control_method", None)
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.html, "write") as write:
            self.html.out = Path(tmp)
            self.html.compare_page()
            self.assertIn("A dash means this wiki page has no value recorded", write.call_args.args[2])
            js = (self.html.out / "compare-data.js").read_text()
            rows, _ = json.JSONDecoder().raw_decode(js.split("=", 1)[1])
        both = rows["roborock-qrevo-2-pro"]["sp"]
        self.assertEqual(both["Wi-Fi band"][0], "Only 2.4 GHz")
        self.assertEqual(both["Control method"][0], "app")
        self.assertNotIn("Wi-Fi band", rows["roborock-saros-20"]["sp"])
        self.assertNotIn("Control method", rows["roborock-qrevo-curv-2-flow-roller-mop"]["sp"])


if __name__ == "__main__":
    unittest.main()
