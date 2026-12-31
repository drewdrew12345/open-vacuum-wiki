"""Store SKUs get a distinct label in model tables and part lookups."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "site"))
import build
import features


class StoreNumbersTest(unittest.TestCase):
    def setUp(self):
        self.html = object.__new__(build.Html)
        self.html._ref_notes = []
        self.sku = {"src": "eureka-auto-parts", "v": "ST0107",
                    "loc": "store record 9704993718562", "quote": "ST0107", "conf": "high"}

    def test_qualification_is_per_record_and_number(self):
        printed = {"src": "bissell-au-products-p1", "loc": "store record 4429770653748, fit list",
                   "v": "1613164"}
        self.assertFalse(features.store_number(printed))
        for change in ({"src": "different"}, {"loc": "store record 4429770653749"}, {"v": "161316"}):
            self.assertTrue(features.store_number({**printed, **change}))
        self.assertFalse(features.store_number(dict(self.sku, loc="line 22")))
        self.assertFalse(features.store_number(None))

    def test_name_number_and_reference_survive_together(self):
        item = {"kind": "filter", "name": "Inlet filter kit", "part_number": self.sku}
        table = self.html.consumables_table("", [item])
        for text in ("Inlet filter kit", "Store number", "ST0107", "store record 9704993718562"):
            self.assertIn(text, table)
        self.assertIn("<blockquote>ST0107</blockquote>", self.html._ref_notes[0])
        part = {"name": "Clean water tank", "category": "solution_tank",
                "part_number": dict(self.sku, v="9FWWC060000", quote="9FWWC060000",
                                    src="tineco-ca-store-rollers-20261230",
                                    loc="store record 10383413641378, fit list")}
        table = self.html.parts_table([part])
        for text in ("Store number", "Clean water tank", "9FWWC060000"):
            self.assertIn(text, table)
        part["part_number"]["loc"] = "line 99"
        self.assertNotIn("Store number", self.html.parts_table([part]))

    def test_same_sku_in_legacy_catalogue_is_not_part_number_evidence(self):
        title = "NES100 Inlet Filter Kit – 1 Filter, 2 Sponges"
        item = {"name": "Inlet filter kit", "kind": "filter", "part_number": self.sku,
                "replacement_name": {"v": title}}
        model = {"id": "eureka-nes100", "brand": "eureka", "consumables": [item]}
        sku = dict(self.sku, loc="product " + title, quote="sku: ST0107", method="shopify_json")
        listing = {"brand": "eureka", "items": [{"category": "filter", "part_number": sku,
                   "name": title, "fits": [{"model": model["id"]}]}]}
        self.html.wiki = {"models": {model["id"]: model}, "families": {}, "part_listings": {"test": listing}}
        with patch.object(features, "prepare_compare"):
            features.prepare(self.html)
        group, = self.html.cons_groups.values()
        self.assertTrue(group["store"])
        self.assertIn("store number ST0107", features.cons_title(group))
        self.assertIn("Store number", self.html.order_number(sku))
        self.assertFalse(self.html.is_store_number(dict(sku, src="another-shop")))
        self.assertFalse(self.html.is_store_number(dict(sku, loc="product another filter")))

    def test_unlinked_variant_keeps_its_name_without_assigning_the_base(self):
        base = {"id": "eureka-neu800", "brand": "eureka"}
        match = dict(self.sku, v="NEU801BL", quote="NEU801BL filter")
        sku = dict(self.sku, v="W0001", quote="sku: W0001", loc="product NEU801BL filter")
        item = {"category": "filter", "name": "NEU801BL filter", "part_number": sku,
                "fits": [{"unlinked": True, "match": match}]}
        listing = {"brand": "eureka", "items": [item]}
        self.html.wiki = {"models": {base["id"]: base}, "families": {}, "part_listings": {"test": listing}}
        with patch.object(features, "prepare_compare"):
            features.prepare(self.html)
        group, = self.html.cons_groups.values()
        self.assertEqual(group["n_models"], 0)
        self.assertFalse(self.html.cons_by_model)
        self.assertEqual(self.html.listing_models("", item), "NEU801BL")
        match["v"] = "A & B"
        item["fits"].append({"model": base["id"], "match": {"v": "NEU800"}})
        with patch.object(self.html, "page_link", return_value="linked") as link:
            self.assertEqual(self.html.listing_models("", item), "A &amp; B, linked")
            link.assert_called_once_with("", base["id"], "NEU800")

    def test_fit_requires_a_quote_and_exactly_one_link_state(self):
        import jsonschema
        import yaml
        defs = yaml.safe_load(build.SCHEMA.read_text())["$defs"]
        fit = defs["part_listings"]["properties"]["items"]["items"]["properties"]["fits"]["items"]
        validator = jsonschema.Draft202012Validator({"$defs": defs, **fit})
        name = {"match": dict(self.sku, v="NEU801BL", quote="NEU801BL filter")}
        self.assertTrue(validator.is_valid(dict(name, unlinked=True)))
        self.assertTrue(validator.is_valid(dict(name, model="model-id")))
        for bad in (name, dict(name, unlinked=False), dict(name, unlinked=True, model="model-id"),
                    {"unlinked": True}, {"unlinked": True, "match": {"v": "NEU801BL"}}):
            self.assertFalse(validator.is_valid(bad), bad)

    def test_listing_title_alone_does_not_name_a_model(self):
        match = {"v": "BELT", "note": "Uncertain <fit>"}
        item = {"name": "BELT", "fits": [{"unlinked": True, "match": match}]}
        self.assertEqual(self.html.listing_models("", item), "Uncertain &lt;fit&gt;")
        del match["note"]
        self.assertEqual(self.html.listing_models("", item), "No confirmed fit.")

    def test_tanks_and_their_lids_have_separate_reverse_lookups(self):
        parts = [("solution_tank", "Clean water tank"), ("recovery_tank", "Dirty water tank"),
                 ("tank_cap", "Clean water tank cap"), ("tank_lid", "Dirty water tank lid"),
                 ("end_cap", "Brush roll end cap"), ("adapter", "Filter adapter")]
        items = [{"name": name, "category": kind, "fits": [{"model": "machine"}],
                  "part_number": dict(self.sku, v=str(index))}
                 for index, (kind, name) in enumerate(parts)]
        listing = {"brand": "test", "items": items}
        self.html.wiki = {"models": {"machine": {"id": "machine", "brand": "test"}},
                          "families": {}, "part_listings": {"test": listing}}
        with patch.object(features, "prepare_compare"):
            features.prepare(self.html)
        groups = self.html.cons_by_model["machine"]
        self.assertEqual([(g["kind"], g["name"]) for g in groups], parts)
        self.assertTrue(all(g["n_models"] == 1 and not g["roles"] for g in groups))
        links = features.model_consumable_links(self.html, "", {"id": "machine"})
        for kind, name in parts:
            self.assertIn(name, links)
            self.assertIn(features.KIND_LABEL[kind][0], links)

    def test_listing_qualification_stays_with_the_product(self):
        item = {"name": 'Brush & filter', "url": "https://example.org/a?b=1&c=2"}
        plain = build.Html.listing_link(item)
        self.assertIn('Brush &amp; filter</a>', plain)
        self.assertNotIn("<p", plain)
        item["part_number"] = dict(self.sku, note='Check the kit <before> ordering.')
        self.assertEqual(build.Html.listing_link(item),
                         plain + '<p class="muted">Check the kit &lt;before&gt; ordering.</p>')

    def test_disputed_title_cannot_supply_a_filter_role(self):
        claim = dict(self.sku, note="The guide describes a different filter material.")
        listing = {"brand": "test", "items": [{"name": "HEPA filter", "category": "filter",
                   "fits": [{"model": "machine"}], "part_number": claim}]}
        model = {"id": "machine", "brand": "test", "consumables": [
            {"name": "Washable foam filter", "kind": "filter", "part_number": dict(self.sku, loc="line 72")}]}
        self.html.wiki = {"models": {"machine": model}, "families": {}, "part_listings": {"test": listing}}
        with patch.object(features, "prepare_compare"):
            features.prepare(self.html)
        group, = self.html.cons_by_model["machine"]
        self.assertEqual(group["roles"], ["foam"])
        self.assertIn("HEPA filter", group["all_names"])
        self.assertEqual(group["listing_notes"], [claim["note"]])

    def test_index_and_title(self):
        group = {"brand": "eureka", "name": "Inlet filter kit", "pn": "ST0107",
                 "kind": "filter", "store": True}
        self.assertIn("store number ST0107", features.cons_title(group))
        self.assertIn("Inlet filter kit", features.cons_title(group))
        self.assertEqual(features.number_link(group), "Store number ST0107")
        self.assertEqual(features.number_link(dict(group, store=False)), "ST0107")


if __name__ == "__main__":
    unittest.main()
