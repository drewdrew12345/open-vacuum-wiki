import json
import unittest

import irobot_articles as rule
import verify_quotes

BASE = "Y414040"
WHITE = "Y414240"
DOCK = "Y454040"
DOCK_WHITE = "Y454240"


def item(code, colour, dock=False):
    path = "roomba-115-combo" + ("-autoempty" if dock else "")
    name = "Roomba® 115 Combo Roboter" + (" + AutoEmpty™ Dock" if dock else "")
    return {"name": name + " – " + colour, "page_id_variant": code, "url": f"https://www.irobot.de/de_DE/{path}/{code}.html"}


ITEMS = [item(BASE, "Schwarz"), item(WHITE, "Weiß"), item(DOCK, "Schwarz", True), item(DOCK_WHITE, "Weiß", True)]


def source(code, variants=ITEMS, wrap="div", metric="Gewicht des Roboters (kg): 2,15", number=None, extra="", title=None):
    selected = next(row for row in ITEMS if row["page_id_variant"] == code)
    heading = selected["name"]
    payload = json.dumps(json.dumps(variants, ensure_ascii=False), ensure_ascii=False)[1:-1]
    payload = payload.replace("{", r"\x7b").replace("}", r"\x7d")
    number = number or code
    data = (f'<html><head><title>{title or heading}</title></head><body><h1>{heading}</h1><p>Description</p>'
            f'<p>Artikelnr. {number} {number.lower()}</p><{wrap}><p>Details (metrisch)</p>'
            f'<p>Verpackungsabmessungen (cm): 35 x 30 x 10</p><p>{metric}</p>'
            f'<p>Abmessungen des Roboters (cm): 29,8 (L) x 30,3 (B) x 7,89 (H)</p><p>Akkutyp: Lithium-Ionen</p></{wrap}>{extra}'
            f'<script>product:{{name: "{heading}", variants: JSON.parse(\'{payload}\')}}</script></body></html>').encode()
    return data, verify_quotes.extract_lines(data)


def check(field="aliases[0]", code=BASE, alias=WHITE, peer=None, main=None, brand="irobot", kind="robot", override=None, domain=None):
    docs = {"primary": main or source(code), "colour": peer or source(alias)}
    catalog = {key: {"url": next(x["url"] for x in ITEMS if x["page_id_variant"] == c), "source_type": "oem_web"}
               for key, c in (("primary", code), ("colour", alias))}
    if domain:
        catalog["colour"]["url"] = catalog["colour"]["url"].replace("www.irobot.de", domain)
    title = "iRobot Roomba 115 Combo Robot" + (" + AutoEmpty Dock" if code == DOCK else "")
    page = {"kind": "model", "brand": brand, "name": f"{title} {code}", "type": kind,
            "model_number": {"src": "primary", "v": code, "quote": f"Artikelnr. {code} {code.lower()}"}}
    key, n, value, unit = {
        "aliases[0]": ("colour", 3, alias, None), "type_basis": ("primary", 1, "Combo Roboter", None),
        "specs.weight_kg": ("primary", 6, "2,15", "kg"), "specs.battery": ("primary", 8, "Lithium-Ionen", None),
        "specs.dimensions": ("primary", 7, "29,8 (L) x 30,3 (B) x 7,89 (H)", None),
        "parts[0].part_number": ("primary", 3, code, None),
    }[field]
    claim = {"src": key, "v": value, "unit": unit, "quote": docs[key][1][n - 1], "loc": f"line {n}, iRobot article 3"}
    claim.update(override or {})
    return rule.problem(field, claim, page, catalog, docs.get)


class ArticleTest(unittest.TestCase):
    def test_same_robot_in_both_colours(self):
        for field in ("aliases[0]", "type_basis", "specs.weight_kg", "specs.dimensions", "specs.battery"):
            self.assertIsNone(check(field), field)
            self.assertIsNone(check(field, code=DOCK, alias=DOCK_WHITE), field)

    def test_same_family_with_a_different_dock(self):
        self.assertTrue(check(alias=DOCK_WHITE))
        self.assertTrue(check(code=DOCK))
        self.assertTrue(check(alias=BASE))
        self.assertTrue(check(peer=source(WHITE, variants=ITEMS[1:])))
        self.assertTrue(check(main=source(BASE, variants=ITEMS[:1])))
        self.assertTrue(check(peer=source(WHITE, variants=ITEMS + ITEMS)))
        changed = [dict(row) for row in ITEMS]
        changed[1]["name"] = "Roomba® 115 Combo Roboter + AutoEmpty™ Dock – Weiß"
        self.assertTrue(check(main=source(BASE, variants=changed)))
        changed[1]["url"] = ITEMS[3]["url"]
        self.assertTrue(check(peer=source(WHITE, variants=changed)))

    def test_article_identity(self):
        for code in (BASE[:-1], BASE + "0", WHITE, "not " + BASE, "except " + BASE):
            self.assertTrue(check(main=source(BASE, number=code)))
        self.assertTrue(check(domain="example.org"))
        self.assertTrue(check(brand="eureka"))
        self.assertTrue(check(kind="upright"))
        self.assertTrue(check(main=source(BASE, title=ITEMS[2]["name"])))
        self.assertTrue(check(main=source(BASE, extra="<p>Artikelnr. Y454040 y454040</p>")))
        self.assertTrue(check("parts[0].part_number"))
        self.assertTrue(check(override={"loc": "line 1, iRobot article 3"}))

    def test_robot_rows_only(self):
        field = "specs.weight_kg"
        for wrapper in ("nav", "aside"):
            self.assertTrue(check(field, main=source(BASE, wrap=wrapper, metric="Gewicht des Docks (kg): 2,15")))
        self.assertTrue(check(field, main=source(BASE, wrap="nav")))
        for label in ("Verpackungsgewicht", "Gewicht des Docks", "Not robot weight"):
            self.assertTrue(check(field, main=source(BASE, metric=f"{label} (kg): 2,15")))
        for change in ({"v": "2,16"}, {"unit": "lb"}, {"src": "colour"}, {"quote": "2,15"}):
            self.assertTrue(check(field, override=change))


if __name__ == "__main__":
    unittest.main()
