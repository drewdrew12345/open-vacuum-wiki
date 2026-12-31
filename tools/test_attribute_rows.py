"""Dirt Devil's full product attributes share a single extracted line."""
import unittest

import attribute_rows
import verify_quotes


def row(label, value):
    return f'<span class="attr-wrap"> <span class="label">{label}</span> <span class="value">{value}</span> </span>'


def check(code="UD1234", model="UD1234", title="Extended Upright", listing="Extended Upright",
          extra="", pre="", post="", wrap="", end="", brand="dirtdevil", label="Cleaning Path", value="13 In",
          field="cleaning_width_in", quote="Cleaning Path 13 In", unit="in", v="13", source_type="oem_web",
          url="https://dirtdevil.com/products/extended", record=10, typ="upright"):
    attrs = row(label, value) + " " + row("Reach", "8 Ft") + (" " + extra if extra else "")
    raw = (f"<html><body><p>Model #:{code}</p><h1>{title}</h1>{pre}<h2>Specs</h2>{wrap}"
           f'<div class="product-main-attributes"><ul><li class="attribute">{attrs}</li></ul></div>'
           f"{end}{post}</body></html>").encode()
    lines = verify_quotes.extract_lines(raw)
    n = lines.index("Specs") + 2
    doc = {"brand": brand, "kind": "model", "type": typ, "model_number": {"v": model}}
    claim = {"v": v, "unit": unit, "loc": f"line {n}, attribute row, model line 1, store record 10", "quote": quote}
    return attribute_rows.problem("specs." + field, claim, doc, raw, lines,
                                  {"url": url, "source_type": source_type}, {record: listing})


class AttributeRows(unittest.TestCase):
    def test_whole_cells(self):
        self.assertIsNone(check())
        self.assertIsNone(check(pre="<h1>Tools Included</h1>"))
        for key, label, value, unit, num in (("cord_length_ft", "Cord Length", "25 Ft", "ft", "25"),
                                             ("motor_current_a", "Motor Amps", "8 Amps", "A", "8"),
                                             ("dust_cup_capacity", "Dirt Cup Capacity", "1.5 Liters", "L", "1.5")):
            self.assertIsNone(check(field=key, label=label, value=value, quote=f"{label} {value}", unit=unit, v=num))

    def test_other_dry_vacuums(self):
        for typ, code, field, label, number, wording, unit in (
                ("handheld", "BD30300V", "weight_lb", "Product Weight", "3.1", "Lbs", "lb"),
                ("stick", "SD22010V", "motor_current_a", "Motor Amps", "2", "Amps", "A"),
                ("canister", "SD40190", "hose_length_ft", "Hose Length", "5", "Ft", "ft"),
                ("handheld", "BD40200V", "runtime_min", "Battery Run Time", "11", "Minutes", "min"),
                ("handheld", "BD40200V", "charge_time_h", "Charge Time", "4.5", "Hours", "h"),
                ("handheld", "BD40200V", "voltage_v", "Battery Volts", "12", "Volts", "V")):
            with self.subTest(field=field):
                value = f"{number} {wording}"
                self.assertIsNone(check(model=code, code=code, typ=typ, field=field, label=label, value=value,
                                        quote=f"{label} {value}", unit=unit, v=number))

    def test_reject_sibling_codes_and_accessory_weights(self):
        for code in ("BD30300V", "SD22010", "SD22010V", "FD50300", "WD21000"):
            self.assertIsNotNone(check(typ="stick", pre=f"<p>Brushroll assembly, {code}</p>"))
            self.assertIsNotNone(check(typ="stick", extra=row("Also fits", code)))
        self.assertIsNotNone(check(typ="stick", extra=row("Note", "Except on this model")))
        self.assertIsNotNone(check(typ="robot"))
        for label in ("Weight", "Box Weight", "Battery Weight", "Tool Weight"):
            self.assertIsNotNone(check(typ="stick", field="weight_lb", label=label, value="3 Lbs",
                                       quote=f"{label} 3 Lbs", unit="lb", v="3"))

    def test_keep_one_machine_and_one_weight(self):
        args = dict(typ="handheld", code="BD30300V", model="BD30300V", field="weight_lb",
                    label="Product Weight", value="3.1 Lbs", quote="Product Weight 3.1 Lbs", unit="lb", v="3.1")
        for label, value in (("Product Name", "Charging Stand"), ("Model", "1234"), ("SKU", "ABC"),
                             ("Product weight", "2 Lbs"), ("Product Weight:", "2 Lbs")):
            self.assertIsNotNone(check(extra=row(label, value), **args))
        for text in ("Excludes this model", "For the charger only", "Charging stand only", "Compare BD30300"):
            self.assertIsNotNone(check(pre=f"<p>{text}</p>", **args))

    def test_reject_other_machine_or_component(self):
        args = dict(typ="handheld", code="BD30300V", model="BD30300V", field="weight_lb",
                    label="Product Weight", value="3.1 Lbs", quote="Product Weight 3.1 Lbs", unit="lb", v="3.1")
        self.assertIsNone(check(pre="<h1>Tools Included</h1><h2>Upholstery Tool</h2><h3>On-board tool storage</h3>", **args))
        for name in ("Cordless Hand Vacuum BD40400", "Hand Vacuum BD30300VX", "Charging Stand", "Replacement Battery for Hand Vacuum"):
            self.assertIsNotNone(check(title=name, listing=name, **args))
        for text in ("Replacement Battery", "Tool only", "Charging Stand"):
            self.assertIsNotNone(check(pre=f"<h2>{text}</h2>", **args))
        self.assertIsNotNone(check(**dict(args, value="Robot 3.1 Lbs", quote="Product Weight Robot 3.1 Lbs")))

    def test_wrong_source_or_product(self):
        for kw in (dict(code="UD1234V"), dict(code="UD123"), dict(code="UD1234 / UD1234V"),
                   dict(title="Different Upright"), dict(record=11), dict(brand="another"),
                   dict(source_type="retailer"), dict(url="https://example.org/products/extended"),
                   dict(pre="<p>Not UD123</p>"), dict(pre="<p>Except UD1234</p>"),
                   dict(pre="<h1>Other machine</h1>"), dict(pre="<p>Model #:UD1234</p>"),
                   dict(wrap="<nav>", end="</nav>"), dict(wrap="<div hidden>", end="</div>")):
            self.assertIsNotNone(check(**kw), kw)

    def test_do_not_extract_a_fragment_or_assign_another_label(self):
        for kw in (dict(extra=row("Cleaning Path", "14 In")), dict(quote="13 In"), dict(v="14"),
                   dict(field="cord_length_ft"), dict(unit="ft"), dict(field="operating_radius_ft"),
                   dict(label="Tool Cleaning Path"), dict(value="13 In except on this model")):
            self.assertIsNotNone(check(**kw), kw)


if __name__ == "__main__":
    unittest.main()
