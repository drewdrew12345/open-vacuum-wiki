import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import device_lists
import dom_lint
import verify_quotes as vq

URL = "https://www.karcher.com/de/de/home-and-garden/produkte/flachfaltenfilter-kfi-4410-p28630050"
WD4 = {"part_number": "13481140", "name": "WD 4 Car Kit"}


def page(heading="Flachfaltenfilter KFI 4410", order="2.863-005.0", devices=(WD4,), printed=("WD 4 Car Kit",), number="2.863-005.0", typ="accessory", cross=(), title="Kompatible Geräte"):
    data = {"product": {"type": typ, "part_number": number, "name": heading, "cross_selling": list(cross), "compatible_devices": list(devices)}}
    text = "1:" + json.dumps(data, separators=(",", ":"))
    pushes = "".join(f"<script>self.__next_f.push({json.dumps([1, text[i:i + 90]])})</script>" for i in range(0, len(text), 90))
    names = "".join(f"<p>{name}</p>" for name in printed)
    return (f"<html><head><title>{heading}</title></head><body><h1>{heading}</h1><p>Bestellnummer: {order}</p><h2>{title}</h2>{names}"
            f"<h2>Passend dazu</h2><p>WD 5</p>{pushes}</body></html>").encode()


def doc(number="1.348-114.0", name="Kärcher WD 4 Car Kit 1.348-114.0", kind="filter", v="2.863-005.0"):
    return {"kind": "model", "id": "karcher-x", "brand": "karcher", "name": name, "model_number": {"v": number},
            "consumables": [{"kind": kind, "name": "Filter", "part_number": {"v": v}}]}


def check(data, d=None, field="consumables[0].part_number", url=URL, others=(), loc=None, source_type="oem_web", quote=None):
    d = d or doc()
    lines, rows = vq.extract_lines(data), dom_lint.index_document(data)[0]
    n = next(i for i, line in enumerate(lines, 1) if line.startswith(("Bestellnummer", "Artikelnummer")))
    item = d["parts" if field.startswith("parts[") else "consumables"][0]
    claim = {"v": item["part_number"]["v"], "quote": quote or lines[n - 1], "loc": loc or f"line {n}, device list {d['model_number']['v']}"}
    return device_lists.problems(field, claim, d, data, lines, rows, others, url, source_type)


class DeviceLists(unittest.TestCase):
    def test_good_page(self):
        self.assertEqual(check(page()), [])
        self.assertEqual(check(page(devices=({"part_number": "13481910", "name": "WD 5"}, WD4), printed=("WD 5", "WD 4 Car Kit"))), [])

    def test_the_machine_must_be_listed_by_number_and_name(self):
        self.assertTrue(check(page(), doc(number="1.348-115.0")))
        self.assertTrue(check(page(devices=({"part_number": "13481150", "name": "WD 4 Car Kit"},))))
        self.assertTrue(check(page(devices=({"part_number": "13481140", "name": "WD 4 Premium"},), printed=("WD 4 Premium", "WD 4 Car Kit"))))
        self.assertTrue(check(page(printed=("WD 5",))))  # in the data but not shown to the reader
        self.assertTrue(check(page(devices=(), cross=(WD4,))))  # only suggested
        self.assertTrue(check(page(title="Passende Produkte")))
        self.assertTrue(check(page(), loc="line 2, device list 1.348-115.0"))

    def test_the_page_must_be_this_accessory(self):
        self.assertTrue(check(page(), url=URL.replace("28630050", "28630060")))
        self.assertTrue(check(page(), url="https://shop.example.com/flachfaltenfilter-kfi-4410-p28630050"))
        self.assertTrue(check(page(number="2.863-006.0")))
        self.assertTrue(check(page(typ="device")))
        self.assertTrue(check(page(), doc(v="2.863-006.0")))
        self.assertTrue(check(page(), others=("2.863-005.0",)))
        self.assertTrue(check(page(), source_type="mfr_product_page_auto"))
        self.assertTrue(check(page(), quote="2.863-005.0"))
        self.assertTrue(check(page(), {**doc(), "brand": "nilfisk"}))
        self.assertTrue(check(page(), field="specs.weight_lb"))

    def test_device_section(self):
        data = page().replace(b"Bestellnummer:", b"Artikelnummer:")
        self.assertEqual(check(data), [])
        for code in ("1348114", "134811400", "13481140A", "13X481140"):
            self.assertTrue(check(page(devices=({**WD4, "part_number": code},))), code)
        for name in ("WD 4", "WD 4 Car Kit Plus", "not WD 4 Car Kit", "except WD 4 Car Kit"):
            self.assertTrue(check(page(devices=({**WD4, "name": name},), printed=(name,))), name)
        for prefix in ("Not", "Except", "Ausgenommen"):
            self.assertTrue(check(page(printed=(prefix, WD4["name"]))), prefix)
        self.assertTrue(check(page(title="Not compatible devices")))
        self.assertTrue(check(page(title="Compatible devices except")))
        self.assertTrue(check(page(printed=(), cross=(WD4,))))
        self.assertTrue(check(page(printed=("WD 4 Car Kit", "WD 5"))))
        self.assertTrue(check(data.replace(b"<h2>Kompatible", b"<h2>Other products</h2><p>WD 4 Car Kit</p><h2>Inkompatible")))
        self.assertTrue(check(data.replace(b"<p>WD 4 Car Kit</p>", b"<nav><p>WD 4 Car Kit</p></nav>")))
        self.assertTrue(check(data.replace(b"<h2>Kompatible", b"<nav><h2>Kompatible").replace(b"<h2>Passend", b"</nav><h2>Passend")))
        self.assertTrue(check(data.replace(b"<h1>", b"<nav><h1>").replace(b"</h1>", b"</h1></nav>")))
        self.assertTrue(check(data.replace(b"KFI 4410", b"KFI 5510", 2)))  # title and heading disagree with product data
        self.assertTrue(check(data.replace(b"Artikelnummer:", b"Artikelnummer: NOT")))

    def test_kind_and_name(self):
        for heading, want in (("Flachfaltenfilter KFI 4410", ("filter", "Flat pleated filter KFI 4410")), ("Vliesfiltertüten, 10 Stück, CV 30/1, CV 38/1", ("bag", "Fleece filter bags, 10 per pack")),
                              ("Motorschutzfilter, 1 Stück, CV 30/1", ("filter", "Motor protection filter")), ("Walzenbürste, Mittel, Rot, 400 mm", ("brush_roll", "Medium red roller brush, 400 mm")),
                              ("HEPA 12 Filter", ("filter", "HEPA 12 filter")), ("Filter bag Renovation WD 4-6", ("bag", "Renovation filter bags")), ("Rubber lip set PU 1030mm/40in", ("squeegee_blade", "Squeegee blades")),
                              ("Disc brush red complete D41", ("other", "Red disc brush")), ("Green pad", ("scrub_pad", "Green pad"))):
            self.assertEqual((device_lists.kind(heading)[1], device_lists.label(heading)), want, heading)
        for heading in ("Zubehoer Set RCV 3", "Halterung für Sauger NT 22/1 Ap Bp", "Filterdeckel", "Filterreinigung", "Premium Spray Bottle", "Pad driver", "Filter bag holder", "Motorfilter-Rahmen"):
            self.assertIsNone(device_lists.kind(heading), heading)
        for heading in ("Not a roller brush", "Except paper filter bags", "Nicht für Walzenbürste", "Cover for cartridge filter"):
            self.assertTrue(check(page(heading=heading)), heading)
        self.assertTrue(check(page(), doc(kind="bag")))
        self.assertTrue(check(page(heading="Halterung für Flachfaltenfilter")))

    def test_accessory_tools(self):
        for heading, category, label in (
            ("Replacement Wall Charger for VC 4s and VC 4s Premium", "electrical", "Replacement wall charger"),
            ("Battery Power 36/50", "battery", "Battery Power, 36/50"),
            ("Starter Kit Battery Power 18/50", "electrical", "Battery Power starter kit, 18/50"),
            ("Vacuum Hose, DN 35, 13ft", "hose", "Vacuum hose, DN 35, 13 ft"),
            ("3,5 m Saugschlauchverlängerung", "hose", "Suction hose extension, 3.5 m"),
            ("Verlängerungssaugrohr", "wand", "Extension tube"),
            ('15" Sidewinder carpet tool w/1.5" neck', "floor_tool", "Sidewinder carpet tool, 15 in"),
            ("Saugpinselset", "attachment", "Dusting brush set"),
            ("Nozzle kit: crevice nozzle, upholstery nozzle, suction brush", "attachment", "Nozzle and dusting brush kit"),
            ("Polsterdüse, DN 35", "upholstery_tool", "Upholstery nozzle, DN 35"),
            ("Holder suction bar complete", "other", "Squeegee storage holder"),
            ("Pad roller shaft", "pad_driver", "Roller pad shaft"),
            ("Schnellladegeraet Battery Power 18 V Dual", "electrical", "Battery Power dual fast charger, 18 V"),
            ("Brush-head R75", "other", "R75 brush head assembly"),
            ("Add-on kit revolving signal light B100/B", "electrical", "Revolving signal light kit"),
            ("Adapter Clip DN 35 auf Konus DN 35", "attachment", "Clip to cone adapter, DN 35"),
            ("Mop clip", "attachment", "Mop clip"),
            ("Squeegee, straight", "squeegee", "Straight squeegee"),
        ):
            data = page(heading=heading)
            d = doc()
            d["parts"] = [{"category": category, "part_number": d.pop("consumables")[0]["part_number"]}]
            self.assertEqual(device_lists.label(heading), label)
            self.assertEqual(check(data, d, field="parts[0].part_number"), [], heading)
            d["parts"][0]["category"] = "filter"
            self.assertTrue(check(data, d, field="parts[0].part_number"), heading)
        for heading in ("Battery Power 36/50 cover", "Starter Kit Battery Power 36", "Saugpinselset Halter",
                        "Vacuum hose, DN 35, 13 ft seal", "Nozzle kit holder", "Suction hose accessories catalog",
                        "Vacuum hose for batteries", "Replacement wall charger for VC 4s housing", "Not a floor nozzle"):
            self.assertIsNone(device_lists.kind(heading), heading)

    def test_accessory_supplies(self):
        for heading, kind, label in (
            ("Filter HEPA 12 VC 4i", "filter", "HEPA 12 filter"),
            ("Entschichtungswalze, Braun, 400 mm", "scrub_pad", "Brown stripping roller pad, 400 mm"),
            ("RVM 4 Mop Set", "mop_pad", "Mop set"),
            ("Filter, Exhaust", "filter", "Exhaust filter"),
            ("Fabric Filter Bag For Dry Vacuum Cleaners", "bag", "Fabric filter bag"),
            ("Filterzakken voor robotstation (3 x 2,5 l)", "bag", "Robot station filter bags, 2.5 L, 3 per pack"),
            ("Wischtuch Set RCV 2, RVC 3 (2 St.)", "mop_pad", "Mopping cloths, 2 per pack"),
            ('WV 6 Narrow Suction Lip (6.7")', "squeegee_blade", "Window squeegee blade, 6.7 in"),
        ):
            self.assertEqual(device_lists.label(heading), label)
            self.assertEqual(check(page(heading=heading), doc(kind=kind)), [], heading)
            self.assertTrue(check(page(heading=heading), doc(kind="belt")), heading)
            self.assertTrue(check(page(heading=heading, typ="detergent"), doc(kind=kind)), heading)

    def test_find(self):
        data = page()
        lines, rows = vq.extract_lines(data), dom_lint.index_document(data)[0]
        pages = {"karcher-accessory-28630050-de-20261230": (URL, data, lines, rows, 2)}
        blank = {**doc(), "consumables": []}
        got = device_lists.find(blank, pages, [])
        self.assertEqual([(g, e["kind"], e["name"], e["part_number"]["v"]) for g, e in got], [("consumables", "filter", "Flat pleated filter KFI 4410", "2.863-005.0")])
        self.assertEqual(device_lists.missing(doc(), got), [])
        self.assertEqual(device_lists.find({**blank, "model_number": {"v": "1.348-115.0"}}, pages, []), [])


if __name__ == "__main__":
    unittest.main()
