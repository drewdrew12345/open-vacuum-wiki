"""Keep manufacturer-labeled dimensions separate on the model and comparison pages."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "site"))
from build import Html, spec_label


class CanisterDimensionsTests(unittest.TestCase):
    def setUp(self):
        self.html = Html(dict(unrendered=[], part_listings={}, known={}, recalls={}, models={},
                              brands=["miele"]), ROOT)
        self.html._ref_notes = []

    def test_canister_measurements_remain_separate_in_comparisons(self):
        path = ROOT / "data/models/miele/miele-complete-c3-calima-powerline-sgfe0.yaml"
        model = yaml.safe_load(path.read_text())
        table = self.html.spec_table(model["specs"])
        self.html.wiki.update(models={model["id"]: model}, families={})
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.html, "write"):
            self.html.out = Path(tmp)
            self.html.compare_page()
            js = (self.html.out / "compare-data.js").read_text()
            data, _ = json.JSONDecoder().raw_decode(js.split("=", 1)[1])
        specs = data[model["id"]]["sp"]
        for label, value in (("Width (as stated)", "19 1/2 in"),
                             ("Height (as stated)", "8 7/8 in"),
                             ("Depth (as stated)", "11 1/8 in")):
            self.assertIn(label, table)
            self.assertEqual(specs[label][0], value)
        self.assertNotIn(spec_label("dimensions"), specs)
        self.assertNotIn(spec_label("cleaning_width_in"), specs)
        self.assertNotIn(spec_label("robot_body_height_mm"), specs)


if __name__ == "__main__":
    unittest.main()
