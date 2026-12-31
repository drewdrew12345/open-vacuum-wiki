import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dom_lint
import name_lists
import verify_quotes as vq

URL = "https://web.archive.org/web/20250427055530id_/https://www.irobot.com/en_US/filter-for-roomba-plus-405-505/4849900.html"
HEADING = "Filter for Roomba® Plus 405 & 505 Combo Robots, 3-Pack"
NAMES = ("Roomba® Plus 405 Combo Robot + AutoWash™ Dock", "Roomba® Plus 505 Combo Robot + AutoWash™ Dock")


def page(heading=HEADING, item="4849900", names=NAMES, intro="Compatible with:", after=(), extra=""):
    rows = "".join(f"<li>{name}</li>" for name in names)
    return (f"<html><head><title>{heading}</title></head><body><h1>{heading}</h1><p>Fits Roomba Plus 405 & 505 Combo Robots.</p><p>Item # {item} {item}</p>{extra}"
            f"<p>$24.99</p><p>{intro}</p><ul>{rows}</ul>{''.join(after)}<p>Warranty</p></body></html>").encode()


def doc(name="iRobot Roomba Plus 505 Combo robot + AutoWash dock N185020", number="N185020", v="4849900", kind="filter"):
    return {"kind": "model", "id": "irobot-x", "brand": "irobot", "name": name, "model_number": {"v": number}, "consumables": [{"kind": kind, "name": "Filter", "part_number": {"v": v}}]}


def check(data, d=None, field="consumables[0].part_number", url=URL, others=(), line=NAMES[1], source_type="oem_web"):
    d = d or doc()
    lines, rows = vq.extract_lines(data), dom_lint.index_document(data)[0]
    n = next(i for i, text in enumerate(lines, 1) if text.startswith("Item #"))
    m = lines.index(line) + 1 if line in lines else 1
    claim = {"v": d["consumables"][0]["part_number"]["v"], "quote": lines[n - 1], "loc": f"line {n}, fit name line {m}"}
    return name_lists.problems(field, claim, d, data, lines, rows, others, url, source_type)


class NameLists(unittest.TestCase):
    def test_dock_part_fit_sentence(self):
        title = "Pad Washing Roller for AutoWash™ dock"
        fit = "The Pad Washing Roller is compatible with Roomba Combo® 10 Max robot + AutoWash™ dock"
        url = URL.replace("4849900", "4847585").replace("filter-for-roomba-plus-405-505", "pad-washing-roller")

        def attempt(sentence=fit, heading=title, extra="", before="", after="", brand="irobot", category="other", address=url):
            data = (f"<body><h1>{heading}</h1>{before}<p>{sentence}</p>{after}<p>Item # 4847585 4847585</p>{extra}</body>").encode()
            d = doc("iRobot Roomba Combo 10 Max robot + AutoWash dock X085020", "X085020", "4847585")
            d.update(brand=brand, parts=[{"name": "Dock pad washing roller", "category": category}])
            return check(data, d, field="parts[0].part_number", line=sentence, url=address)

        self.assertEqual(attempt(), [])
        for old, new in (("10 Max", "10 Max Plus"), ("10 Max", "10"), ("10 Max", "10 series"), (" is ", " is not "),
                         ("with ", "with all except "), ("Roller", "Tray"), (" + AutoWash™ dock", ""), ("AutoWash", "AutoEmpty")):
            self.assertTrue(attempt(fit.replace(old, new)), new)
        self.assertTrue(attempt(heading="Pad Washing Roller cover for AutoWash™ dock"))
        self.assertTrue(attempt(heading="Pad Washing Roller for AutoEmpty™ dock"))
        self.assertTrue(attempt(extra="<p>Compatible with:</p><p>Roomba 694</p>"))
        self.assertTrue(attempt(extra="<p>Item # 1234567 1234567</p>"))
        self.assertTrue(attempt(before="<nav>", after="</nav>"))
        self.assertTrue(attempt(before="<div hidden>", after="</div>"))
        self.assertTrue(attempt(brand="shark"))
        self.assertTrue(attempt(category="brush_roll"))
        self.assertTrue(attempt(address=url.replace("4847585", "4847586")))

    def test_good_page(self):
        self.assertEqual(check(page()), [])
        self.assertEqual(check(page(intro="Bags hold up to 75 days of dirt. Only compatible with:")), [])
        self.assertEqual(check(page(), url=URL.split("id_/")[1]), [])

    def test_names(self):
        same = (("iRobot Roomba 115 Combo Robot + AutoEmpty Dock", "Roomba® 115 Combo Robot Vacuum & Mop + AutoEmpty™ Dock"), ("Roomba 694 Robot Vacuum", "Roomba® 694 robot"),
                ("iRobot Roomba Electro Plus 5-in-1 Disinfecting Hard Floor Cleaner", "Roomba® Electro Plus 5-in-1 Disinfecting Hard Floor Cleaners."))
        for a, b in same:
            self.assertEqual(name_lists.machine(a), name_lists.machine(b))
        other = (("Roomba Plus 505 Combo robot + AutoWash dock", "Roomba® Plus 505X Combo Robot + AutoWash™ Dock"), ("Roomba 105 Combo Robot", "Roomba® 105 Vac Robot"),
                 ("Roomba 105 Combo Robot", "Roomba® 105 Combo Robot + AutoEmpty™ Dock"), ("Roomba i5 Robot Vacuum", "Roomba Combo® i5 Robot Vacuum & Mop"), ("Roomba i5 Robot Vacuum", "Roomba® i5+ Robot Vacuum"),
                 ("Roomba i3 Robot Vacuum", "Roomba® i3 Robot Vacuum and Mop"))
        for a, b in other:
            self.assertNotEqual(name_lists.machine(a), name_lists.machine(b))

    def test_the_machine_must_be_on_the_line(self):
        self.assertTrue(check(page(), line=NAMES[0]))
        self.assertTrue(check(page(names=NAMES[:1], after=("<p>Not compatible with:</p>", f"<p>{NAMES[1]}</p>"))))
        self.assertTrue(check(page(names=NAMES[:1], after=("<p>You may also like</p>", f"<p>{NAMES[1]}</p>"))))
        self.assertTrue(check(page(intro="Not compatible with:")))
        self.assertTrue(check(page(names=("AutoWash™ dock for Roomba Combo® 10 Max robots",))))
        self.assertTrue(check(page(), doc(name="iRobot Roomba Plus 505X Combo robot + AutoWash dock N184020", number="N184020")))
        self.assertTrue(check(page(after=("<p>Compatible with:</p>", "<p>Roomba® 694 Robot</p>"))))  # two lists

    def test_the_page_must_be_this_part(self):
        self.assertTrue(check(page(), url=URL.replace("4849900", "4849901")))
        self.assertTrue(check(page(), url="https://www.example.com/en_US/filter/4849900.html"))
        self.assertTrue(check(page(extra="<p>Item # 4849901 4849901</p>")))
        self.assertTrue(check(page(), doc(v="4849901")))
        self.assertTrue(check(page(), doc(kind="bag")))
        self.assertTrue(check(page(), others=("4849900",)))
        self.assertTrue(check(page(), {**doc(), "brand": "shark"}))
        self.assertTrue(check(page(), source_type="retailer"))
        self.assertTrue(check(page(), field="specs.weight_lb"))

    def test_kind_and_label(self):
        for heading, want in ((HEADING, ("filter", "Filter, 3 per pack")), ("3-pk Replacement Filter for Roomba® Max 705 Vac Robot, 3-Pack", ("filter", "Filter, 3 per pack")),
                              ("DualClean™ Mop Pads for Roomba® Plus 405 & 505 Combo Robots, 6-Pack", ("mop_pad", "Mop pads, 6 per pack")), ("Battery for Roomba® 104, 105 Robots", ("battery", "Battery")),
                              ("Multi-Surface Rubber Brush for Roomba® Plus 405", ("brush_roll", "Multi-surface rubber brush")), ("Replenishment Kit | Roomba® Max 705 Vac Robots", ("other", "Replenishment kit")),
                              ("Edge-Sweeping Brush for Roomba® 115 Combo Robots, 3-Pack", ("other", "Edge-sweeping side brush, 3 per pack")), ("Carbon AllergenLock™ Debris Bags", ("bag", "Dirt disposal bags"))):
            self.assertEqual((name_lists.kind(heading)[1], name_lists.label(heading)), want, heading)
        for heading in ("Brush Cover for Roomba® 104 Robots", "Filter Door for Roomba® 105", "Roomba® 105 Combo Robot", "Dust Bin and Filter for Roomba® 105", "Side Brush Module"):
            self.assertIsNone(name_lists.kind(heading), heading)

    def test_find(self):
        data = page()
        lines, rows = vq.extract_lines(data), dom_lint.index_document(data)[0]
        n = lines.index("Item # 4849900 4849900") + 1
        got = name_lists.find({**doc(), "consumables": []}, {"irobot-part-4849900-20261230": (URL, data, lines, rows, n)}, [])
        self.assertEqual([(g, e["kind"], e["name"], e["part_number"]["v"]) for g, e in got], [("consumables", "filter", "Filter, 3 per pack", "4849900")])


if __name__ == "__main__":
    unittest.main()
