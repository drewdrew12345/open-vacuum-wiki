"""The local validator must read the same support and accessory cards as CI."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_accessory_cards as accessories
import test_model_lists as support
import validate


class SavedCards(unittest.TestCase):
    def check(self, raw, doc, path, node, stored=None):
        digest = hashlib.sha256(raw).hexdigest()
        reg = {node["src"]: {"sha256": digest, "source_type": "oem_web"}}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, EVIDENCE_DIR=tmp), patch.dict(validate.REG, reg):
            folder = Path(tmp, "by-sha256")
            folder.mkdir()
            folder.joinpath(digest).write_bytes(raw if stored is None else stored)
            return validate.check_node(node, "claim", path, doc)

    def test_support_type_depends_on_the_whole_list_and_exact_card(self):
        node = {"src": "shark-support-list-test", "loc": "list line 11",
                "quote": support.ZU[2], "v": "Upright Vacuums"}
        doc = support.page()
        self.assertFalse(self.check(support.html(), doc, "type_basis", node))
        for raw, page, change in [
                (support.html(), support.page("ZU562"), {}),
                (support.html(), support.page(typ="stick"), {}),
                (support.html(total=3), doc, {}),
                (support.html(), doc, {"v": "Stick"}),
                (support.html(), doc, {"loc": "list line 8"}),
                (support.html(), doc, {"quote": "ZU561"})]:
            self.assertTrue(self.check(raw, page, "type_basis", {**node, **change}))

    def test_number_must_be_on_the_right_accessory_card_in_the_verified_copy(self):
        doc = dict(accessories.doc(), kind="model")
        number = doc["consumables"][0]["part_number"]
        path = "consumables[0].part_number"
        self.assertFalse(self.check(accessories.html(), doc, path, number))
        self.assertTrue(self.check(accessories.html(), doc, path, number, stored=b"changed"))
        self.assertTrue(self.check(accessories.html(title="Henry HVR160X"), doc, path, number))
        for key, value in (("v", "913686"), ("quote", "913686"), ("loc", "accessory card 1427")):
            self.assertTrue(self.check(accessories.html(), doc, path, {**number, key: value}))

    def test_ordinary_claim_still_needs_its_quote(self):
        node = {"src": "numatic-a", "loc": "line 1", "v": "604165", "quote": "604165"}
        with patch.object(validate, "find", return_value=[]):
            self.assertTrue(self.check(accessories.html(), dict(accessories.doc(), kind="model"),
                                       "consumables[0].part_number", node))


if __name__ == "__main__":
    unittest.main()
