#!/usr/bin/env python3
"""Numatic's accessory cards: the stock number in a card's button counts only on that machine's own page.

  python3 tools/test_accessory_cards.py
"""
import copy, os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import accessory_cards as A
import verify_quotes as vq


def card(key, number, name, label=None, title_class="jet-woo-product-title"):
    return (f'<div><h5 class="{title_class}"><a href="/p/{key}/">{name}</a></h5><a href="/p/{key}/" class="button" data-product_id="{key}" '
            f'data-product_sku="{number}" aria-label="Read more about &ldquo;{label or name}&rdquo;">Read more</a></div>')


CARDS = (card(241, "604165", "12&#8243; TriTex Filter", '12&quot; TriTex Filter') + card(242, "607300", "AS0 Kit") + card(6880, "604015", "NVM-1CH HepaFlo Filter Bags")
         + card(9, "", "11&#8243; TriTex Filter") + card(77, "913686", "NX300 Battery") + card(1427, "909559", "12&#8243; TriTex Filter", '12&quot; TriTex Filter'))


def html(cards=CARDS, title="Henry HVR160", h1="Henry", head="Available Kits and Accessories", after=""):
    return (f"<html><head><title>{title}</title></head><body><h1>{h1}</h1><p>Hello.</p><span class='elementor-icon-list-text'>{head}</span>"
            f"{cards}<h4>Solutions for Industries</h4>{after}<footer>x</footer></body></html>").encode()


def claim(v, key=241, quote=None):
    return {"v": v, "quote": quote or v, "src": "numatic-a", "loc": f"accessory card {key}"}


def doc(entry=None, group="consumables", code="HVR160"):
    return {"brand": "numatic", "model_number": {"v": code}, group: [entry or {"kind": "filter", "part_number": claim("604165")}]}


def check(data=None, entry=None, group="consumables", name="part_number", code="HVR160", source="numatic-a", kind="oem_web"):
    page = doc(entry, group, code)
    return A.problems(f"{group}[0].{name}", page[group][0].get(name) or claim("x"), page, data or html(), source, kind)


class Cards(unittest.TestCase):
    def test_loc(self):
        self.assertEqual(A.card_loc("accessory card 241"), "241")
        for loc in ("accessory card", "card 241", "accessory card 241, line 3", None):
            self.assertIsNone(A.card_loc(loc))

    def test_the_three_fields(self):
        self.assertEqual(check(), [])
        self.assertEqual(check(entry={"kind": "filter", "replacement_name": claim("12″ TriTex Filter")}, name="replacement_name"), [])
        bag = {"kind": "bag", "type_code": claim("NVM-1CH", 6880, "NVM-1CH HepaFlo Filter Bags"), "part_number": claim("604015", 6880)}
        self.assertEqual(check(entry=bag, name="type_code") + check(entry=bag), [])
        self.assertEqual(check(entry={"category": "battery", "part_number": claim("913686", 77)}, group="parts"), [])

    def test_wrong_values(self):
        self.assertIn("the card gives 604165", check(entry={"kind": "filter", "part_number": claim("604166")})[0])
        self.assertIn("no such", check(entry={"kind": "filter", "part_number": claim("604165", 2410)})[0])
        self.assertIn("another kind", check(entry={"kind": "belt", "part_number": claim("604165")})[0])
        self.assertIn("another kind", check(entry={"kind": "filter", "part_number": claim("607300", 242)})[0])  # a kit
        self.assertIn("no usable stock number", check(entry={"kind": "filter", "part_number": claim("", 9)})[0])
        self.assertIn("no bag code", check(entry={"kind": "filter", "type_code": claim("12")}, name="type_code")[0])
        mixed = {"kind": "filter", "part_number": claim("604165"), "replacement_name": claim("12″ TriTex Filter", 1427)}
        self.assertIn("mixes two", check(entry=mixed)[0])

    def test_only_this_machines_own_page(self):
        for code in ("HVR200", "HVR16", "HVR160H", "HET160", "VR160"):
            self.assertIn("not exactly this model", check(code=code)[0], code)
        for title in ("Henry HVR160H", "Henry HVR160 Plus", "Vacuums", "Henry HVR160-11"):
            self.assertIn("not exactly this model", check(html(title=title))[0], title)
        pair = html(title="CV570 / CVD570", h1="CVD570")
        self.assertEqual(check(pair, code="CV570") + check(pair, code="CVD570"), [])
        self.assertTrue(check(pair, code="CV57"))
        self.assertIn("own product page", check(source="henkel-a")[0])
        self.assertIn("own product page", check(kind="retailer_listing")[0])

    def test_only_cards_under_the_heading(self):
        for head in ("You may also like", "Related products", "Specifications"):
            self.assertEqual(A.cards(html(head=head)), {}, head)
        self.assertEqual(A.cards(html(cards="", after=CARDS)), {})
        self.assertEqual(A.cards(b"%PDF-1.4"), {})

    def test_the_button_repeats_the_name(self):
        self.assertEqual(A.cards(html(card(1, "604165", "12&#8243; TriTex Filter", "11&quot; TriTex Filter"))), {})
        self.assertEqual(A.cards(html(card(1, "604165", "X Filter") + card(1, "604166", "X Filter"))), {})  # one id, two numbers
        self.assertEqual(A.cards(html(card(1, "604165", "X Filter", title_class="price"))), {})

    def test_kinds(self):
        for name, want in {"H13 Post Motor Filter": ("consumables", "filter"), "805mm Replacement Blade Set": ("consumables", "squeegee_blade"), "Numatic Quick Spare Battery": ("parts", "battery"),
                           "500MM PadLoc Drive Board": ("parts", "pad_driver"), "300mm Octo Polyscrub Brush": ("parts", "other")}.items():
            self.assertEqual(A.kind(name), want, name)
        for name in ("Filter Housing", "Battery Charger", "NX300 Dual Charging Dock (No Cable)", "Car & Stair Kit", "65mm Soft Dusting Brush", "Brush & Upholstery Tool", "2m FloMax Hose"):
            self.assertIsNone(A.kind(name), name)

    def test_find_agrees_with_the_check(self):
        page = {"brand": "numatic", "model_number": {"v": "HVR160"}}
        found = A.find(page, {"numatic-a": (html(), "2026-11-02")})
        self.assertEqual([e["part_number"]["v"] for _g, e in found], ["604165", "604015", "913686"])  # the second TriTex card is left out
        full = {**page, "consumables": [e for g, e in found if g == "consumables"], "parts": [e for g, e in found if g == "parts"]}
        for group in ("consumables", "parts"):
            for i, entry in enumerate(full[group]):
                for name, node in entry.items():
                    if isinstance(node, dict):
                        self.assertEqual(A.problems(f"{group}[{i}].{name}", node, full, html(), "numatic-a", "oem_web"), [], name)
        self.assertEqual(A.find({**page, "model_number": {"v": "HVR200"}}, {"numatic-a": (html(), None)}), [])


class OpenType(unittest.TestCase):
    """A type the page already calls the editor's call does not block a correction elsewhere on a Tier B page."""
    OLD = {"tier": "B", "type": "canister", "type_basis": {"v": "Hi-Line", "quote": "x", "note": "so the wiki type canister is an editor's call"}}

    def test_only_when_nothing_about_it_changed(self):
        self.assertTrue(vq.type_left_open(copy.deepcopy(self.OLD), self.OLD))
        changed = {**self.OLD["type_basis"], "v": "Canister"}
        for new, old in (({**self.OLD, "type": "upright"}, self.OLD), ({**self.OLD, "tier": "A"}, self.OLD), ({**self.OLD, "type_basis": changed}, self.OLD),
                         (self.OLD, None), (self.OLD, {**self.OLD, "tier": "C"}), (self.OLD, {**self.OLD, "type_basis": changed})):
            self.assertFalse(vq.type_left_open(new, old))
        plain = {**self.OLD, "type_basis": {"v": "Hi-Line", "quote": "x", "note": "mapped from the maker's category"}}
        self.assertFalse(vq.type_left_open(plain, plain))


if __name__ == "__main__":
    unittest.main()
