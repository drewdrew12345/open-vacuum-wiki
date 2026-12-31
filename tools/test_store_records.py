"""Check that a store title only gives a part to the exact models it names, and that a claim must match its record."""
import copy, json, os, sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import store_records as R
import verify_quotes as V
import yaml


def page(brand, name, *aliases, **kw):
    return {"id": f"{brand}-x", "kind": "model", "brand": brand, "type": "robot", "model_number": {"v": name}, "aliases": [{"v": a} for a in aliases], **kw}


SHOP = json.dumps({"products": [
    {"id": 11, "title": "MOVA Dust Box Filter for P50 Pro Ultra / P10 Pro Ultra", "variants": [{"sku": "20010100001259"}]},
    {"id": 12, "title": "MOVA Side Brush for P10 Pro Ultra", "variants": [{"sku": "20010100001918"}, {"sku": "20010100001919"}]},
    {"id": 13, "title": "MOVA P10 Pro Ultra Robot Vacuum and Mop", "variants": [{"sku": "P10"}]},
    {"id": 14, "title": "MOVA Dust Bag for P10 Pro Ultra", "variants": []},
]}).encode()


class StoreRecordTests(unittest.TestCase):
    def test_titles_that_offer_a_part(self):
        for title, doc, part in (
                ("Dreame 5L Dust Bag (D20 Pro Plus/D20 Plus)", page("dreame", "D20 Plus"), "5L Dust Bag"),
                ("Dreame L10s Ultra/L20 Ultra Dust Bags (3-pack)", page("dreame", "L20 Ultra"), "Dust Bags"),
                ("Dreame L10s Pro Gen2 Dust Box Filter", page("dreame", "L10s Pro Gen 2"), "Dust Box Filter"),
                ("Shop-Vac® Filter Replacement Kit for 5430524, 5430525", page("shopvac", "5430525"), "Filter Replacement Kit"),
                ("Clean Tank Assembly for SpotClean ProHeat SmartMix 3924H", page("bissell", "3924H"), "Clean Tank Assembly"),
                ("Roborock Washable Filter Replacement for F25, F25LT, F25 Combo", page("roborock", "F25 LT"), "Washable Filter Replacement"),
                ("Roborock 3 Packs Disposable Dust Bags for H60 Hub Ultra and H60 Hub Pro Cordless Vacuum Cleaner", page("roborock", "H60 Hub Ultra"), "3 Packs Disposable Dust Bags"),
                ("Roborock Filter*2pcs for Dyad Pro, Dyad Pro Combo", page("roborock", "Dyad Pro"), "Filter*2pcs"),
                ("Proscenic P10 Pro-Roller Brush", page("proscenic", "P10 Pro"), "Roller Brush"),
                ("Proscenic F10 Ultra/ F10 Pro-Dirty Water Tank Assembly", page("proscenic", "F10 Pro"), "Dirty Water Tank Assembly"),
                ("NEC490BL Dust Bag – 5‑Pack Genuine Replacement Bags", page("eureka", "NEC490BL"), "Dust Bag")):
            self.assertEqual(R.offer(title, doc), part, title)

    def test_titles_that_do_not(self):
        for title, doc in (
                ("Dreame Side Brush for L40 Ultra Gen 2/D20 Pro Plus", page("dreame", "L40 Ultra")),  # a longer name is another model
                ("Dreame D9 Max Gen 2 Accessory Cleaning Kit", page("dreame", "D9 Max")),
                ("Roborock Washable Filter for Saros 20 Sonic", page("roborock", "Saros 20")),
                ("Dreame Aqua10 Ultra Roller Accessory Cleaning Kit", page("dreame", "Aqua10 Ultra")),
                ("Roborock Dust Bag for S8 Pro Ultra, S8+, Q5+", page("roborock", "S8")),
                ("Proscenic P10 Pro-Roller Brush", page("proscenic", "P10")),  # the hyphen ends the name, "Pro" is part of it
                ("Proscenic F10 Ultra/ F10 Pro-Dirty Water Tank Assembly", page("proscenic", "F10")),
                ("Roborock Filter*2pcs for Dyad Pro Combo", page("roborock", "Dyad Pro")),
                ("Roborock Washable Filter*2 pcs for Qrevo Curv Series, Qrevo Edge Series", page("roborock", "Qrevo Curv")),
                ("Roborock Washable Filter*2 pcs for Dyad, Flexi Pro", page("roborock", "Dyad")),  # one word may be a range
                ("Dreame Dust Box Filter (X40 Series/L40 Ultra)", page("dreame", "X40 Ultra")),  # a series names no single model
                ("Narwal Flow 2 Robot Vacuum & Mop", page("narwal", "Flow 2")),  # the vacuum itself
                ("Q20 Plus + Accessory Kit", page("proscenic", "Q20 Plus")),  # a bundle with the vacuum
                ("Roborock Main Brush Cover for Q7 M5", page("roborock", "Q7 M5")),
                ("Dreame L40 Ultra Accessory Cleaning Kit - Membership", page("dreame", "L40 Ultra"))):
            self.assertIsNone(R.offer(title, doc), title)

    def test_label_leaves_out_the_models(self):
        self.assertEqual(R.label("Flat Mop Pad D20 Pro Plus/D20 Plus"), "Flat mop pad")
        self.assertEqual(R.label("12 Packs Disposable Dust Bags"), "Disposable dust bags, 12-pack")
        self.assertEqual(R.label("Z20/Z30 Pet Deshedding Kit"), "Z20/Z30 pet deshedding kit")

    def test_own_record_by_stock_number(self):
        doc = page("blackanddecker", "BHFEA640WG", type="stick")
        shop = lambda title, *skus: json.dumps({"products": [{"id": 7, "title": title, "variants": [{"sku": s} for s in skus]}]}).encode()
        check = lambda data, field, v, quote: R.problems(field, {"v": v, "quote": quote, "loc": "store record 7"}, doc, data, "blackanddecker-auto-catalogue", "oem_web")
        own = shop("SUMMITSERIES Select Cordless Stick Vacuum", "BHFEA640WG")
        self.assertEqual(check(own, "model_number", "BHFEA640WG", "BHFEA640WG"), [])
        self.assertEqual(check(own, "type_basis", "Stick Vacuum", "SUMMITSERIES Select Cordless Stick Vacuum"), [])
        self.assertTrue(check(own, "type_basis", "Robot Vacuum", "SUMMITSERIES Select Cordless Stick Vacuum"))
        self.assertTrue(check(shop("SUMMITSERIES Select Cordless Stick Vacuum", "BHFEA640WG", "BHFEA640WP"), "model_number", "BHFEA640WG", "BHFEA640WG"))
        self.assertTrue(check(shop("Filter for Cordless Stick Vacuum", "BHFEA640WG"), "type_basis", "Stick Vacuum", "Filter for Cordless Stick Vacuum"))

    def test_vacuum_cleaner_at_the_end_of_a_title(self):
        self.assertTrue(R.is_machine("Roborock F25 ALT Wet and Dry Vacuum Cleaner", page("roborock", "F25 ALT")))
        self.assertTrue(R.is_machine("Roborock Q5 DuoRoller+ Robot Vacuum Cleaner with Auto-Empty Dock", page("roborock", "Q5 DuoRoller+")))
        self.assertFalse(R.is_machine("Roborock F25 ALT Wet and Dry Vacuum Cleaner", page("roborock", "F25")))
        self.assertFalse(R.is_machine("Roborock F25 ALT Wet and Dry Vacuum Cleaner Filter", page("roborock", "F25 ALT")))

    def test_a_part_names_the_model_on_a_tier_c_page_only(self):
        def check(field, v, ident, name, tier):
            title = {11: "MOVA Dust Box Filter for P50 Pro Ultra / P10 Pro Ultra", 13: "MOVA P10 Pro Ultra Robot Vacuum and Mop"}[ident]
            return R.problems(field, {"v": v, "quote": title, "loc": f"store record {ident}"}, page("mova", name, tier=tier), SHOP, "mova-auto-parts", "oem_web")
        self.assertEqual(check("model_number", "P50 Pro Ultra", 11, "P50 Pro Ultra", "C"), [])
        self.assertTrue(check("model_number", "P50 Pro Ultra", 11, "P50 Pro Ultra", "B"))
        self.assertTrue(check("model_number", "P50 Pro Ultra", 11, "P50 Pro Ultra", "A"))
        self.assertTrue(check("model_number", "P50 Pro", 11, "P50 Pro", "C"))  # a longer name is another model
        self.assertTrue(check("type_basis", "Robot", 11, "P50 Pro Ultra", "C"))
        self.assertEqual(check("model_number", "P10 Pro Ultra", 13, "P10 Pro Ultra", "A"), [])

    def test_fit_lists_in_the_description(self):
        for title, body, doc, part in (
                ("Dreame Dust Box Filter (X60 Series)", "<p>Clean air.</p><p><strong>Compatible with Dreame robot vacuums:</strong></p><p>X60 Max Ultra Complete, X60 Ultra</p><p>Specifications:</p>", page("dreame", "X60 Ultra"), "Dust Box Filter"),
                ("Brush Belt for Big Green", "<p>Suitable for Big Green carpet washers 64P8F, 48F3G, 48F3F.</p>", page("bissell", "48F3G"), "Brush Belt"),
                ("Belt Style 5", "Part number 1LU0310X00 is compatible with models UD70105, UD30007DI, UD70180.", page("dirtdevil", "UD70180"), "Belt Style 5"),
                ("Solution Tank with Cap for PowerDash", "The Solution Tank works with the following models FH50700, FH50702 and FH50710.", page("hoover", "FH50702"), "Solution Tank with Cap"),
                ("Belt Style 5", "compatible with models UD30007DI, UD70180.", page("dirtdevil", "UD30007"), None),  # a longer number is another model
                ("Dreame Regular Mop Pads", "Compatible with Dreame robot vacuums: X Series, X50 Ultra series", page("dreame", "X50 Ultra"), None),
                ("Vacmaster Foam Wet Filter", "Fits most vacuums and model VQ407S.", page("vacmaster", "VQ407S"), None),
                ("Dreame Rubber Brush", "Not compatible with X50 Ultra, X60 Ultra.", page("dreame", "X50 Ultra"), None),
                ("Broom Vac Dirt Cup w/ Filter Assy", "Compatible with BD45000", page("dirtdevil", "BD45000"), "Broom Vac Dirt Cup w/ Filter Assy"),
                ("Dreame X60 Ultra Robot Vacuum", "Works with Dreame X60 Ultra dust bag", page("dreame", "X60 Ultra"), None)):
            self.assertEqual(R.offer(title, doc, R._text(body)), part, title)
        self.assertEqual([R.kind(t)[1] for t in ("Bag Chamber Filter", "Filter Bag Allergen Type O", "5L Dust Bag", "Pre-Motor Filter Kit")], ["filter", "bag", "bag", "filter"])
        shop = json.dumps({"products": [{"id": 5, "title": "Brush Belt for Big Green", "body_html": "Suitable for Big Green carpet washers 64P8F, 48F3G", "variants": [{"sku": "2037460"}]}]}).encode()
        check = lambda loc: R.problems("consumables[0].part_number", {"v": "2037460", "quote": "2037460", "loc": loc}, page("bissell", "48F3G"), shop, "bissell-au-products-p1", "oem_web")
        self.assertEqual(check("store record 5, fit list"), [])
        self.assertTrue(check("store record 5"))  # the title alone names no model

    def test_a_headed_list_with_one_name_per_line(self):
        item = lambda *names: "<p>Replacement roller.</p><h3>Compatible Models</h3><ul>" + "".join(f"<li>{n}</li>" for n in names) + "</ul><p>Check your S9 model and part number before ordering.</p>"
        body = item("FLOOR ONE S9 Artist Pro", "FLOOR ONE S7 Stretch Ultra")
        title = "Tineco FLOOR ONE S9 Artist Pro/Steam/S7 Stretch Ultra Replacement Brush Roller"
        for model, fits in (("FLOOR ONE S7 STRETCH ULTRA", True), ("FLOOR ONE S9 Artist Pro", True), ("FLOOR ONE S7 Stretch", False), ("FLOOR ONE S9 Artist", False), ("S9", False)):
            self.assertEqual(R.offer(title, page("tineco", model), R._text(body)) is not None, fits, model)
        self.assertEqual(R.fit_list(R._text(item("This roller belongs to the S7 range of floor washers sold here", "FLOOR ONE S5")), "tineco"), set())  # a sentence ends the list
        self.assertEqual(R.fit_list(R._text(item("FLOOR ONE S5", "Not FLOOR ONE S6", "FLOOR ONE S7")), "tineco"), {"floor one s5"})
        self.assertEqual(R.fit_list(R._text(item("All S7 models")), "tineco"), set())
        self.assertEqual(R.label(R._part_title(title, "tineco")), "Brush roller")

    def test_code_lists(self):
        for body, want in (
                ("Fits models: | FH15000V | FH15010V | FH15020V |", "fh15000v fh15010v fh15020v"),
                ("Fits the following models: BH55400V BH55440VCD BH55410V", "bh55400v bh55440vcd bh55410v"),
                ("Models Fit: FH55050PC, FH55010, FH55000 |", "fh55050pc fh55010 fh55000"),
                ("The Brush Roll fits the HVRPWR 40V 12\" Upright (CH90600V, CH91600V). It can be removed.", "ch90600v ch91600v"),
                ("Hose assembly for SpotClean models 3861F & 3861P. Part number 1641366.", "3861f 3861p"),
                ("Compatible with SpotClean Turbo models: 15582, 1558H, and CleanView Lift-Off 1190G. Part number 1636056", "15582 1558h 1190g"),
                ("compatible with the Multi-Surface Uprights; UD76300V, UD76400 and UD76410. The wand", "ud76300v ud76400 ud76410"),
                ("Fits the following vacs: | Vacmaster VP205, VHB305P 0101, VF409 | Vacmaster Professional VF410P", "vp205 vf409 vf410p"),  # 0101 is one version
                ("For the HEPA Vac, model VK811PH. | Note: nozzle not compatible with other hoses, such as Vacmaster VWM510, VWMB508.", "vk811ph"),
                ("Does not fit models UH77100 or UH77110.", ""),
                ("Fits models UH77100 and UH77110 except units made in 2019.", ""),
                ("Fits models SC886 with serial numbers above 500.", ""),
                ("Works with 40V Batteries: CH27280 and CH27312.", ""),
                ("Designed for models beginning with VK811PH.", ""),
                ("Fits the UH77100 Series.", ""),
                ("Replacement for part 1636056.", ""),
                ("Runs for 1800 seconds.", ""),
                ("Power your NEC410BK longer.", "")):
            self.assertEqual(R.coded_list(body), set(want.split()), body)

    def test_spares_are_filed_from_a_fit_list_only(self):
        for part, want in (("Hose Assembly with Cover", ("parts", "hose")), ("Dirt Tank Gasket", ("parts", "seal")), ("SpotClean Clean Tank Assembly", ("parts", "solution_tank")),
                           ("BROOM VAC DIRT CUP W/ FILTER ASSY", ("parts", "other")), ("SINGLE BRUSHROLL NOZZLE", ("parts", "floor_tool")), ("Inlet Filter", ("consumables", "filter")),
                           ("Dirt Cup Lid with Gasket", None), ("Post Motor Filter Door", None), ("Dirty Tank Latch with Spring", None), ("Nozzle Cover Assembly", None), ("Dry Tank & Filter Assembly", None)):
            self.assertEqual(R.filed(part), want, part)
        self.assertEqual([R.filed("Dirt Tank Assembly", t)[1] for t in ("upright", "spot")], ["other", "recovery_tank"])
        self.assertIsNone(R.offer("BISSELL Hose for SpotClean 3861F", page("bissell", "3861F")))
        doc, stop = page("bissell", "3861F"), "This product is discontinued. "
        self.assertEqual([R.offer("Hose for SpotClean", doc, x + "For SpotClean model 3861F.") for x in ("", stop)], ["Hose", None])

    def test_short_stock_numbers(self):
        for sku, want in (("BSVF1", "BSVF1"), ("PVF110", "PVF110"), ("VF110WPDQ", "VF110WPDQ"), ("BUNDLE47", None), ("KIT200", None), ("P10", None), ("R039", None), ("2IN1", None)):
            self.assertEqual(R.stock_number("Replacement Filter", [sku]), want, sku)
        shop = json.dumps({"products": [{"id": 6, "title": "Filter for PHV1810 Cordless Pivot Vacuum", "body_html": "", "variants": [{"sku": "PHV1810"}]}]}).encode()
        doc = page("blackanddecker", "PHV1810")
        self.assertEqual(R.find(doc, {"blackanddecker-x": shop}, {"blackanddecker-x": {}}), [])
        self.assertTrue(R.problems("consumables[0].part_number", {"v": "PHV1810", "quote": "PHV1810", "loc": "store record 6"}, doc, shop, "blackanddecker-x", "oem_web"))

    def test_a_claim_must_match_its_record(self):
        doc = page("mova", "P10 Pro Ultra")
        def bad(field, v, loc, quote=None, source="mova-products-json", kind="mfr_product_page_auto", doc=doc):
            return R.problems(field, {"v": v, "loc": f"store record {loc}", "quote": v if quote is None else quote}, doc, SHOP, source, kind)
        number, name = "consumables[0].part_number", "consumables[0].replacement_name"
        title = "MOVA Dust Box Filter for P50 Pro Ultra / P10 Pro Ultra"
        self.assertEqual(bad(number, "20010100001259", 11), [])
        self.assertEqual(bad(name, title, 11), [])
        self.assertTrue(bad(number, "20010100001258", 11))                       # not this record's number
        self.assertTrue(bad(number, "20010100001259", 11, quote="20010100001"))   # cut short
        self.assertTrue(bad(name, "Dust Box Filter for P10 Pro Ultra", 11))       # not the whole title
        self.assertTrue(bad("parts[0].part_number", "20010100001918", 12))        # two stock numbers: which one fits?
        self.assertTrue(bad(number, "20010100001259", 99))                        # no such record
        self.assertTrue(bad(number, "20010100001259", 11, source="dreame-products-json"))
        self.assertTrue(bad(number, "20010100001259", 11, kind="retailer"))
        self.assertTrue(bad(number, "20010100001259", 11, doc=page("mova", "P10 Ultra")))
        self.assertTrue(bad("specs.weight_lb", "20010100001259", 11))
        self.assertEqual(bad("model_number", "P10 Pro Ultra", 13, "MOVA P10 Pro Ultra Robot Vacuum and Mop"), [])
        self.assertEqual(bad("type_basis", "Robot Vacuum", 13, "MOVA P10 Pro Ultra Robot Vacuum and Mop"), [])
        self.assertTrue(bad("type_basis", "Robot Vacuum", 13, "MOVA P10 Pro Ultra Robot Vacuum and Mop", doc={**doc, "type": "upright"}))
        self.assertTrue(bad("model_number", "P10 Pro Ultra", 14, "MOVA Dust Bag for P10 Pro Ultra"))  # a part is not the vacuum
        self.assertEqual(R.records(b"<html>"), {})

    def test_brushes_without_a_stock_number_are_filed_by_name(self):
        titles = {1: "Main Brush for Roborock Q10 S5, Q10 X5", 2: "Side Brush for Q10 S5 (2 pcs)", 3: "Replacement Kit for Q10 S5", 4: "Main Brush for Q10 S5+"}
        data = json.dumps({"products": [{"id": i, "title": title, "variants": [{"sku": ""}]} for i, title in titles.items()]}).encode()
        doc = page("roborock", "Q10 S5")
        found = R.find(doc, {"roborock-x": data}, {"roborock-x": {}})
        self.assertEqual([(g, e["category"], e["replacement_name"]["v"]) for g, e in found], [("parts", "brush_roll", titles[1]), ("parts", "other", titles[2])])
        self.assertFalse(any("part_number" in e for _g, e in found))
        for g, e in found:
            self.assertEqual(R.problems("parts[0].replacement_name", e["replacement_name"], doc, data, "roborock-x", "oem_web"), [])
        doc["parts"] = [{"name": "Side brush", "category": "other", "part_number": {"v": "1"}}]
        self.assertEqual([e["category"] for _g, e in R.missing(doc, found)], ["brush_roll"])

    def test_the_quote_checker_uses_it_and_the_writer_only_adds(self):
        registry = {"mova-products-json": {"sha256": "a" * 64, "source_type": "mfr_product_page_auto", "retrieved": "2026-11-03"}}
        claim = {"src": "mova-products-json", "loc": "store record 13", "quote": "MOVA P10 Pro Ultra Robot Vacuum and Mop", "conf": "high"}
        doc = page("mova", "P10 Pro Ultra", tier="B", model_number={"v": "P10 Pro Ultra", **claim}, type_basis={"v": "Robot Vacuum", **claim}, consumables=[], sources=["mova-products-json"])
        doc.pop("aliases")
        text = yaml.safe_dump(doc, sort_keys=False)
        new = R.missing(doc, R.find(doc, {"mova-products-json": SHOP}, registry))
        self.assertEqual([(g, e["name"], "part_number" in e) for g, e in new], [("consumables", "Dust box filter", True), ("parts", "Side brush", False), ("consumables", "Dust bag", False)])
        self.assertEqual({c["method"] for _, e in new for k, c in e.items() if isinstance(c, dict)}, {"shopify_json"})
        after = yaml.safe_load(R.add(text, new))
        self.assertEqual({k: v for k, v in after.items() if k not in ("consumables", "parts")}, {k: v for k, v in doc.items() if k != "consumables"})
        def fails(d):
            out = []
            V.check_page(d, registry, {"a" * 64: SHOP}, out, None, {})
            return out
        self.assertEqual(fails(after), [])
        wrong = copy.deepcopy(after)
        wrong["consumables"][0]["part_number"].update(v="20010100009999", quote="20010100009999")
        self.assertEqual(len(fails(wrong)), 1)
        self.assertEqual(R.missing(after, R.find(after, {"mova-products-json": SHOP}, registry)), [])


    def test_the_writer_accepts_quoted_keys_and_never_empties_a_page(self):
        entry = ("consumables", {"kind": "filter", "name": "Filter", "part_number": {"v": "XF1"}})
        for text in ('"id": "x"\n"consumables":\n- "kind": "bag"\n  "name": "Bag"\n"sources":\n- "s"\n', '"id": "x"\n"consumables": []\n"sources":\n- "s"\n', '"id": "x"\n"sources":\n- "s"\n'):
            after = yaml.safe_load(R.add(text, [entry]))
            self.assertEqual([after["consumables"][-1], after["sources"], after["id"]], [entry[1], ["s"], "x"])
        folder = os.path.dirname(os.path.abspath(R.__file__))
        for name in sorted(os.listdir(folder)):  # a writer that fails half way must not have opened the page yet
            if name.endswith(".py") and not name.startswith("test_"):
                with open(os.path.join(folder, name), encoding="utf-8") as stream:
                    self.assertNotRegex(stream.read(), r"\.write\((?:store_records\.)?(?:add|insert|add_specs)\(", name)

    def test_validate_defers_on_escaped_store_titles(self):
        import validate
        node = lambda loc: {"v": "Pads & Discs", "quote": "Pads & Discs", "src": "shop", "loc": loc, "conf": "high"}
        def errors(loc, strict):
            with mock.patch.dict(validate.REG, {"shop": {"url": "https://shop.example/products.json"}}), \
                    mock.patch.object(validate, "find", return_value=[]), \
                    mock.patch.object(validate, "cached_page_text", return_value=None), \
                    mock.patch.object(validate, "saved_page_failure", return_value=strict):
                return validate.check_node(node(loc), "claim", "consumables[0].replacement_name", {"id": "x"})
        for loc in ("store record 11", "store record 11, fit list", "product data, Specs: Pads"):
            self.assertEqual(errors(loc, None), [], loc)
            self.assertEqual(len(errors(loc, "the title says something else")), 1, loc)
        self.assertEqual(len(errors("line 4", None)), 1)


if __name__ == "__main__":
    unittest.main()
