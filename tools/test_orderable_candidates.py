"""Offline tests for the read-only replacement offer inventory."""
import copy
import json
import unittest
from unittest.mock import patch

import orderable_candidates as candidates


class OfferInventory(unittest.TestCase):
    def setUp(self):
        self.doc = {"kind": "model", "brand": "mova", "type": "robot", "id": "mova-p50-pro-ultra",
                    "name": "MOVA P50 Pro Ultra", "model_number": {"v": "P50 Pro Ultra"}, "sources": []}

    def test_empty_pages(self):
        self.assertTrue(candidates.eligible(self.doc))
        self.assertTrue(candidates.eligible(dict(self.doc, tier="B", consumables=[{"name": "filter"}])))
        self.assertFalse(candidates.eligible(dict(self.doc, tier="C"), explicit=True))
        self.assertFalse(candidates.eligible(dict(self.doc, kind="family")))
        for group, field in (("parts", "part_number"), ("consumables", "replacement_name")):
            doc = {**self.doc, group: [{field: {"v": "item"}}]}
            self.assertFalse(candidates.eligible(doc))
            self.assertTrue(candidates.eligible(doc, explicit=True))

    def test_only_this_makers_exact_offer(self):
        shop = json.dumps({"products": [
            {"id": 11, "title": "MOVA Dust Box Filter for P50 Pro Ultra / P10 Pro Ultra", "variants": [{"sku": "20010100001259"}]},
            {"id": 12, "title": "MOVA Dust Box Filter for P50 Pro Ultra Plus", "variants": [{"sku": "20010100001260"}]},
            {"id": 13, "title": "MOVA Side Brush for P50 Pro", "variants": [{"sku": "20010100001261"}]}]}).encode()
        reg = {k: {"url": "https://example.test/products.json", "sha256": k, "source_type": "oem_web"}
               for k in ("mova-list", "other-list", "mova-missing")}
        def read(key):
            self.assertNotEqual(key, "other-list")
            return shop if key == "mova-list" else None

        original = copy.deepcopy(self.doc)
        report = candidates.Brand("mova", reg, {}, read).report(self.doc, False)
        self.assertEqual(len(report["offers"]), 1)
        self.assertEqual(report["offers"][0]["entry"]["part_number"]["v"], "20010100001259")
        self.assertEqual(report["offers"][0]["finder"], "store_records")
        self.assertEqual(self.doc, original)

    def test_failures_remain_visible_and_original_not_edited(self):
        item = {"part_number": {"v": "123", "src": "mova-accessory"}}
        before = copy.deepcopy(self.doc)
        def checker(trial, registry, cache, failures, **kw):
            self.assertIs(kw["base_doc"], self.doc)
            self.assertTrue(kw["strict_dom"])
            self.assertEqual(trial["sources"], ["mova-accessory"])
            self.assertEqual(trial["parts"], [item])
            failures.append((trial["id"], "model_number", "old quote failed"))

        with patch.object(candidates.quotes, "check_page", checker):
            self.assertEqual(candidates.check_offer(self.doc, "parts", item, {}, {}), [["model_number", "old quote failed"]])
        self.assertEqual(before, self.doc)

    def test_every_applicable_finder_and_separate_attachments(self):
        for brand, matcher in (("irobot", "name_lists"), ("bissell", "series_lists"), ("karcher", "device_lists")):
            scan = candidates.Brand(brand, {}, {}, lambda _: None)
            self.assertEqual({reader.__name__ for reader, _ in scan.offers(dict(self.doc, brand=brand))},
                             {"part_pages", "store_records", "spec_rows", "accessory_cards", "box_list", matcher})
        scan = candidates.Brand("ecovacs", {}, {}, lambda _: None)
        scan.cards = [("ecovacs-doc", [], "US")]
        with patch.object(candidates.fit_cards, "find", return_value=[]) as finder, \
             patch.object(candidates.box_list, "additions", return_value=("ecovacs-doc", {"attachments": [{"name": "tool"}]})):
            report = scan.report(dict(self.doc, brand="ecovacs"), False)
        finder.assert_called_once()
        self.assertFalse(report["offers"])
        self.assertEqual(report["attachments"][0]["entry"]["name"], "tool")


if __name__ == "__main__":
    unittest.main()
