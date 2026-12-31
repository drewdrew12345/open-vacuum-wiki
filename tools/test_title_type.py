#!/usr/bin/env python3
"""Unit tests for a type_basis that reads the machine type from the maker's title.

  python3 tools/test_title_type.py

`line N and title`: body line N lists the exact model code and the title names one machine
type. `line N, title and line M`: the title fits two types and line M settles which one.
"""
import hashlib, os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_quotes as vq

LIST = "This supports the following models: AZ4000, AZ4002, AZ4000C and AZ4002W."


def page(title, *lines, wrap="{}"):
    body = "".join(f"<p>{line}</p>" for line in lines)
    return f"<div class='article'><h1>{title}</h1>{wrap.format(body)}</div>".encode()


class TitleType(unittest.TestCase):
    def check(self, data, typ, value, code="AZ4002", line=LIST, settle=None, source_type="oem_web",
              others=("AZ4000",), loc=None):
        """Failures for one page that cites `data`, through check_page."""
        lines = vq.extract_lines(data)
        n = lines.index(line) + 1
        if loc is None:
            loc = f"line {n} and title" if settle is None else f"line {n}, title and line {lines.index(settle) + 1}"
        sha = hashlib.sha256(data).hexdigest()
        doc = {"kind": "model", "tier": "A", "id": "acme-x", "brand": "acme", "type": typ,
               "model_number": {"v": code, "src": "acme-doc", "quote": line, "loc": f"line {n}", "conf": "high"},
               "type_basis": {"v": value, "src": "acme-doc", "quote": line, "loc": loc, "conf": "high"},
               "sources": ["acme-doc"]}
        reg = {"acme-doc": {"sha256": sha, "source_type": source_type}}
        catalog = {"acme": [("acme-x", code)] + [(f"acme-{c.lower()}", c) for c in others]}
        fails = []
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "by-sha256"))
            with open(os.path.join(tmp, "by-sha256", sha), "wb") as f:
                f.write(data)
            old = os.environ.get("EVIDENCE_DIR")
            os.environ["EVIDENCE_DIR"] = tmp
            try:
                vq.check_page(doc, reg, {}, fails, catalog=catalog)
            finally:
                if old is None:
                    del os.environ["EVIDENCE_DIR"]
                else:
                    os.environ["EVIDENCE_DIR"] = old
        return [f[2] for f in fails if f[1] == "type_basis"]

    def ok(self, *a, **k):
        self.assertEqual(self.check(*a, **k), [])

    def bad(self, text, *a, **k):
        got = self.check(*a, **k)
        self.assertTrue(any(text in g for g in got), f"wanted {text!r}, got {got}")

    def test_loc(self):
        self.assertEqual(vq.type_basis_title("line 2 and title"), (2, None))
        self.assertEqual(vq.type_basis_title("line 2, title and line 7"), (2, 7))
        for loc in ("line 2", "lines 2 and 7", "title", "line 2 and title page", None):
            self.assertIsNone(vq.type_basis_title(loc))

    def test_series_title_with_model_list_passes(self):
        self.ok(page("AZ4000 Series Acme Upright Vacuum - Quick Start Guide", LIST), "upright", "Upright Vacuum")

    def test_wrong_type_or_value_fails(self):
        data = page("AZ4000 Series Acme Upright Vacuum", LIST)
        self.bad("title does not name the type stick", data, "stick", "Upright Vacuum")
        self.bad("value is not in the title", data, "upright", "Upright Vac Deluxe")

    def test_one_line_rule_is_unchanged(self):
        data = page("AZ4000 Series Acme Upright Vacuum", LIST)
        n = vq.extract_lines(data).index(LIST) + 1
        self.bad("does not contain the model code and a form word", data, "upright", "Upright Vacuum", loc=f"line {n}")

    def test_retailer_title_fails(self):
        self.bad("maker's own document", page("AZ4000 Acme Upright Vacuum", LIST), "upright", "Upright Vacuum",
                 source_type="retailer_listing")

    def test_code_must_be_exact(self):
        self.bad("does not contain the model code", page("AZ4000 Series Acme Upright Vacuum", LIST),
                 "upright", "Upright Vacuum", code="AZ4003")

    def test_title_naming_another_model_needs_a_shared_line(self):
        alone = "Similar models AZ4002"
        self.bad("names another model that the code line does not list",
                 page("Acme AZ4000 Upright Vacuum", alone), "upright", "Upright Vacuum", line=alone)

    def test_related_product_rows_fail(self):
        data = page("Acme Upright Vacuum", LIST, wrap="<div class='swiper-slide'>{}</div>")
        self.assertTrue(self.check(data, "upright", "Upright Vacuum"))

    def test_heading_cannot_be_the_code_line(self):
        title = "Acme AZ4002 Upright Vacuum"
        self.bad("code line is a heading", page(title, "Body text"), "upright", "Upright Vacuum", line=title)

    def test_parts_titles_fail(self):
        for title in ("Acme Upright Vacuum Filters", "Replacement Belt for Acme Upright Vacuum"):
            self.bad("title does not name the type", page(title, LIST), "upright", "Upright Vacuum")

    def test_a_product_group_counts(self):
        self.ok(page("AZ4002 Little Acme | Acme Carpet Cleaners", LIST), "carpet_cleaner", "Carpet Cleaners")
        self.bad("title does not name the type", page("Bags for Acme Upright Vacuums", LIST), "upright", "Upright Vacuums")
        self.assertEqual(vq.title_types("Acme Flow FlowWash Mop System – Acme Robotics")[0], set())

    def test_shape_words_need_a_vacuum(self):
        for title, value in (("Acme Handheld Steamer", "Handheld"), ("Acme Handheld Scrubber", "Handheld")):
            self.bad("title does not name the type", page(title, LIST), "handheld", value)

    def test_loose_words_do_not_count(self):
        self.bad("title does not name the type", page("Acme 18V Hard Floor Cordless Vacuum", LIST), "wet_clean", "Hard Floor")
        self.bad("title does not name the type", page("Acme 110V Dust Extractor", LIST), "carpet_cleaner", "Extractor")

    def test_hard_floor_counts_only_with_a_mop(self):
        self.ok(page("Acme Hard Floor Spin Mop", LIST), "wet_clean", "Hard Floor Spin Mop")
        self.ok(page("Acme Cordless Hard Floor Mop", LIST), "wet_clean", "Hard Floor Mop")
        self.bad("title does not name the type", page("Acme Hard Floor Steam Mop", LIST), "wet_clean", "Hard Floor Steam Mop")
        self.ok(page("Acme Hard Floor Steam Mop", LIST), "steam_mop", "Steam Mop")

    def test_upright_carpet_cleaner_is_not_an_upright(self):
        settle = "Upright storage keeps it out of the way"
        data = page("Acme Upright Carpet Cleaner Vacuum", LIST, settle)
        self.bad("names another machine", data, "upright", "Upright", settle=settle)

    def test_wet_dry_needs_a_settling_line(self):
        shop, floor = "The large tank suits garage and workshop messes", "It vacuums and mops hard floors"
        data = page("Acme Wet/Dry Vacuum", LIST, shop, floor, "It is easy to clean")
        self.bad("also fits wet_clean", data, "wet_dry", "Wet/Dry Vacuum")
        self.bad("also fits wet_dry", data, "wet_clean", "Wet/Dry Vacuum")
        self.ok(data, "wet_dry", "Wet/Dry Vacuum", settle=shop)
        self.ok(data, "wet_clean", "Wet/Dry Vacuum", settle=floor)
        self.bad("does not settle", data, "wet_dry", "Wet/Dry Vacuum", settle=floor)
        self.bad("does not settle", data, "wet_clean", "Wet/Dry Vacuum", settle="It is easy to clean")

    def test_gallons_or_peak_hp_make_a_wet_dry_title_a_shop_vac(self):
        for title in ("Acme 6-Gal Wet/Dry Vacuum", "Acme 5.5 Peak HP Wet/Dry Vacuum", "Acme Wet/Dry Vacuum with Leaf Blower"):
            self.ok(page(title, LIST), "wet_dry", "Wet/Dry Vacuum")
            self.bad("title does not name the type", page(title, LIST), "wet_clean", "Wet/Dry Vacuum")
        self.bad("also fits wet_clean", page("Acme 0.2 Gallon Wet/Dry Vacuum Mop", LIST), "wet_dry", "Wet/Dry Vacuum")

    def test_ordinary_names_for_a_type(self):
        self.ok(page("Acme Cordless HandVac", LIST), "handheld", "HandVac")
        self.ok(page("Acme Portable Carpet & Upholstery Cleaner", LIST), "carpet_cleaner", "Carpet & Upholstery Cleaner")
        self.bad("title does not name the type", page("Acme Upholstery Cleaner", LIST), "carpet_cleaner", "Upholstery Cleaner")

    def test_wet_and_dry_robot_is_a_robot(self):
        for title in ("Acme Wet & Dry Robot Vacuum", "Acme Wet/Dry Robot Vacuum"):
            self.ok(page(title, LIST), "robot", "Robot Vacuum")
            self.bad("title does not name the type", page(title, LIST), "wet_dry", "Wet")

    def test_mop_in_a_robot_or_steam_mop_title_is_not_a_second_type(self):
        self.ok(page("Acme Robot Vacuum and Mop", LIST), "robot", "Robot Vacuum")
        self.ok(page("Acme Steam Mop", LIST), "steam_mop", "Steam Mop")
        self.bad("also fits wet_clean", page("Acme Stick Vacuum and Mop", LIST), "stick", "Stick Vacuum")

    def test_shop_vac_brand_name_settles_nothing(self):
        others = {"wet_clean"}
        self.assertTrue(vq._settles("A shop vac for the home", "wet_dry", others, "acme"))
        for line in ("Shop-Vac® Store", "Shop Vac Wet/Dry Vacuum"):
            self.assertFalse(vq._settles(line, "wet_dry", others, "shopvac"), line)
        self.assertTrue(vq._settles("Shop-Vac® vacuum for the garage", "wet_dry", others, "shopvac"))

    def test_settling_line_must_not_be_about_another_model(self):
        other = "The AZ4000 shop vac suits a garage"
        data = page("Acme Wet/Dry Vacuum", LIST, other)
        self.bad("settling line names another model", data, "wet_dry", "Wet/Dry Vacuum", settle=other)

    def test_every_title_counts(self):
        data = (b"<html><head><title>Acme Upright Carpet Cleaner</title></head><body><h1>Acme Upright Vacuum</h1><p>"
                + LIST.encode() + b"</p></body></html>")
        self.bad("names another machine", data, "upright", "Upright Vacuum")

    def test_long_code_line_fails(self):
        line = LIST + " word" * 40
        self.bad("(cap 40)", page("Acme Upright Vacuum", line), "upright", "Upright Vacuum", line=line)


class ToolExtractedPages(unittest.TestCase):
    """validate.py reads the title for a Tier B type_basis too, and only for a type_basis."""

    def errors(self, title, value, path="type_basis"):
        import validate as va
        data = page(title, LIST)
        n = vq.extract_lines(data).index(LIST) + 1
        node = {"v": value, "src": "acme-auto", "quote": LIST, "loc": f"line {n} and title",
                "method": "page_title", "retrieved": "2026-12-29"}
        entry = {"url": "https://acme.example/az4002", "sha256": hashlib.sha256(data).hexdigest()}
        with mock.patch.dict(va.REG, {"acme-auto": entry}), mock.patch.dict(va.AUTO_SRC, {"acme-auto": "acme"}), \
                mock.patch.dict(va.MFR_HOSTS, {"acme": {"acme.example"}}), mock.patch.object(vq, "evidence_bytes", lambda *a, **k: data):
            return va.check_auto_node(node, "claim", "acme", path)

    def test_title_names_the_type(self):
        self.assertEqual(self.errors("AZ4000 Series Upright Vacuum", "Upright"), [])

    def test_title_names_another_type(self):
        self.assertTrue(any("not in quote" in e for e in self.errors("AZ4000 Series Stick Vacuum", "Upright")))

    def test_only_for_the_type(self):
        self.assertTrue(any("not in quote" in e for e in self.errors("AZ4000 Series Upright Vacuum", "Upright", "specs.filtration")))


class SavedPagesOnCheckedPages(unittest.TestCase):
    """validate.py accepts a crawler-saved page on a Tier A page only when verify_quotes.py proves the quote from it."""

    DATA = page("AZ4002 Upright Vacuum", LIST)

    def errors(self, quote=LIST, data=DATA):
        import validate as va
        n = vq.extract_lines(self.DATA).index(LIST) + 1
        node = {"v": "AZ4002", "src": "acme-auto", "quote": quote, "loc": f"line {n}", "conf": "high"}
        doc = {"kind": "model", "tier": "A", "id": "acme-x", "brand": "acme", "type": "upright",
               "model_number": node, "sources": ["acme-auto"]}
        entry = {"url": "https://acme.example/az4002", "sha256": hashlib.sha256(self.DATA).hexdigest(),
                 "source_type": "mfr_product_page_auto"}
        with mock.patch.dict(va.REG, {"acme-auto": entry}), mock.patch.dict(va.AUTO_SRC, {"acme-auto": "acme"}), \
                mock.patch.dict(va._SAVED, {"catalog": {"acme": [("acme-x", "AZ4002")]}}), \
                mock.patch.object(vq, "evidence_bytes", lambda *a, **k: data):
            return va.check_node(node, "claim", "model_number", doc)

    def test_proven(self):
        self.assertEqual(self.errors(), [])

    def test_quote_not_on_the_saved_page(self):
        self.assertEqual(len(self.errors(quote="AZ4002 is our best upright yet.")), 1)

    def test_saved_page_missing(self):
        self.assertIn("not on this machine", self.errors(data=None)[0])

    def test_each_page_is_judged_on_its_own(self):
        for _ in range(20):  # a freed page's memory address can be reused by the next one
            self.assertEqual(self.errors(), [])
            self.assertEqual(len(self.errors(quote="AZ4002 is our best upright yet.")), 1)


class CheckedPair(unittest.TestCase):
    """tools/type-checked.yaml lifts one refusal, for the page, source and line pair it names."""
    MENU, CODE, FORM = "Acme Sweeper AZ4000", "Acme Whirl AZ4002", "Deep clean with the Acme canister vacuum."

    def check(self, checked, form=None, typ="canister"):
        data = page("Acme Whirl AZ4002 – Swivel and Shine", self.MENU, self.CODE, self.FORM, "A filter for the bin.")
        lines = vq.extract_lines(data)
        loc = f"lines {lines.index(self.CODE) + 1} and {lines.index(form or self.FORM) + 1}"
        keys = frozenset((i, s, lines.index(c) + 1, lines.index(f) + 1) for i, s, c, f in checked)
        with mock.patch.object(vq, "type_checked", lambda: keys):
            return TitleType().check(data, typ, "canister vacuum", line=self.CODE, loc=loc)

    def test_lifts_only_the_named_pair(self):
        refusal = "type_basis document is not a single-model sheet"
        mine = ("acme-x", "acme-doc", self.CODE, self.FORM)
        self.assertEqual(self.check([]), [refusal])
        self.assertEqual(self.check([mine]), [])
        self.assertEqual(self.check([("acme-y",) + mine[1:]]), [refusal])
        self.assertEqual(self.check([(mine[0], "acme-other") + mine[2:]]), [refusal])

    def test_both_lines_are_still_checked(self):
        other = "A filter for the bin."
        got = self.check([("acme-x", "acme-doc", self.CODE, other)], form=other)
        self.assertIn("type_basis form line does not contain a form word for type canister", got)
        got = self.check([("acme-x", "acme-doc", self.CODE, self.MENU)], form=self.MENU)
        self.assertIn("type_basis form line names another model", got)

    def test_an_entry_needs_a_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "c.yaml")
            with open(path, "w") as f:
                f.write("checked:\n- {id: a, source: b, lines: [1, 2]}\n- {id: c, source: d, lines: [3, 4], why: read it}\n")
            self.assertEqual(vq.type_checked(path), {("c", "d", 3, 4)})


class PartNeedsASource(unittest.TestCase):
    def fails(self, parts, base=None):
        doc = {"kind": "model", "tier": "A", "id": "acme-x", "brand": "acme", "parts": parts}
        out = []
        vq.check_page(doc, {}, {}, out, base_doc=base and {**doc, "parts": base})
        return [f[1:] for f in out if f[2] == "entry cites no source"]

    def test_a_new_part_must_cite_something(self):
        bare = {"name": "Brush roller", "category": "brush_roll", "part_number": None, "notes": "Replace every six months."}
        cited = {**bare, "part_number": {"v": "BR1", "src": "acme-doc", "quote": "Brush roller BR1", "conf": "high"}}
        self.assertEqual(self.fails([cited, bare]), [("parts[1]", "entry cites no source")])
        self.assertEqual(self.fails([cited]), [])
        # one that was already on the page does not block an unrelated edit
        self.assertEqual(self.fails([bare], base=[bare]), [])

    def test_a_new_attachment_must_cite_something(self):
        def fails(attachments, base=()):
            out = []
            vq.check_page({"id": "acme-1", "attachments": attachments}, {}, {}, out,
                          base_doc={"id": "acme-1", "attachments": list(base)})
            return [f[1] for f in out if f[2] == "entry cites no source"]
        bare = {"name": "Dust brush", "standard": True}
        cited = {**bare, "ref": {"src": "acme-doc", "quote": "Dust brush •"}}
        self.assertEqual(fails([cited, bare]), ["attachments[1]"])
        self.assertEqual(fails([bare], base=[bare]), [])


class OneModelDocument(unittest.TestCase):
    """tools/one-model-documents.yaml vouches for a maker PDF that mentions another model in passing."""
    LINES = ["ACME WHIRL", "A wet and dry vacuum cleaner for the shop", "Order no. AZ4002", "Power 1200 W",
             "Nozzle, fits AZ4000", "Power of the AZ4000 900 W"]

    def check(self, checked, spec="Power 1200 W", data=None):
        from test_dom_lint import _pdf
        data = _pdf(self.LINES) if data is None else data
        lines = vq.extract_lines(data)
        at = lambda text: next(n for n, l in enumerate(lines, 1) if l.strip() == text)
        node = lambda text, **k: {"src": "acme-doc", "quote": lines[at(text) - 1], "loc": f"line {at(text)}", "conf": "high", **k}
        doc = {"kind": "model", "tier": "A", "id": "acme-x", "brand": "acme", "type": "wet_dry",
               "model_number": node(self.LINES[2], v="AZ4002"),
               "type_basis": {**node(self.LINES[2], v="wet and dry"), "loc": f"lines {at(self.LINES[2])} and {at(self.LINES[1])}"},
               "specs": {"motor_power_w": node(spec, v="1200", unit="W")}, "sources": ["acme-doc"]}
        reg, fails = {"acme-doc": {"sha256": "0" * 64, "source_type": "oem_spec_sheet"}}, []
        with mock.patch.object(vq, "evidence_bytes", lambda *a, **k: data), \
                mock.patch.object(vq, "one_model_documents", lambda: frozenset(checked)):
            vq.check_page(doc, reg, {}, fails, catalog={"acme": [("acme-x", "AZ4002"), ("acme-y", "AZ4000")]})
        return sorted(f[1] for f in fails)

    def test_needs_an_entry_for_this_page_and_source(self):
        refused = ["specs.motor_power_w", "type_basis"]
        self.assertEqual(self.check([]), refused)
        self.assertEqual(self.check([("acme-y", "acme-doc"), ("acme-x", "acme-other")]), refused)
        self.assertEqual(self.check([("acme-x", "acme-doc")]), [])

    def test_a_line_about_another_model_is_still_refused(self):
        self.assertEqual(self.check([("acme-x", "acme-doc")], spec=self.LINES[5]), ["specs.motor_power_w"])

    def test_web_pages_do_not_qualify(self):
        data = ("<html><body>" + "".join(f"<p>{l}</p>" for l in self.LINES) + "</body></html>").encode()
        self.assertEqual(self.check([("acme-x", "acme-doc")], data=data), ["specs.motor_power_w", "type_basis"])

    def alias(self, printed, checked=(("acme-x", "acme-doc"),)):
        from test_dom_lint import _pdf
        data = _pdf(printed)
        quote = vq.extract_lines(data)[len(printed) - 1]
        doc = {"kind": "model", "tier": "A", "id": "acme-x", "brand": "acme", "model_number": {"v": "AZ4002"},
               "aliases": [{"v": "AZ4002WM", "src": "acme-doc", "quote": quote, "loc": f"line {len(printed)}", "conf": "high"}]}
        reg, fails = {"acme-doc": {"sha256": "0" * 64, "source_type": "oem_manual"}}, []
        with mock.patch.object(vq, "evidence_bytes", lambda *a, **k: data), \
                mock.patch.object(vq, "one_model_documents", lambda: frozenset(checked)):
            vq.check_page(doc, reg, {}, fails, catalog={"acme": [("acme-x", "AZ4002"), ("acme-y", "AZ4000")]})
        return [f[2] for f in fails if f[1].startswith("aliases")]

    def test_two_names_on_different_lines_of_a_confirmed_manual(self):
        refused = ["alias is not evidenced by the model code"]
        printed = ["ACME AZ4002 SERIES", "Power 1200 W", "Rating AZ4002WM, AZ40******"]
        self.assertEqual(self.alias(printed), [])
        self.assertEqual(self.alias(printed, checked=()), refused)
        # the manual has to print the page's model number, and the cited line must not name another model
        self.assertEqual(self.alias(["ACME WHIRL SERIES", "Power 1200 W", "Rating AZ4002WM"]), refused)
        self.assertEqual(self.alias(["ACME AZ4002 SERIES", "Power 1200 W", "Rating AZ4002WM or AZ4000"]), refused)

    def test_an_entry_needs_a_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "c.yaml")
            with open(path, "w") as f:
                f.write("checked:\n- {id: a, source: b}\n- {id: c, source: d, why: read it}\n")
            self.assertEqual(vq.one_model_documents(path), {("c", "d")})


def run():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


class OwnTitle(TitleType):
    """`page title`: the title of the maker's own page names the model and the type by itself."""
    def own(self, title, typ, value, code="AZ4002", more=(), extra="", loc="page title", **kw):
        data = f"<html><head><title>{title}</title>{extra}</head><body><h1>{title}</h1>{''.join(f'<p>{x}</p>' for x in more)}</body></html>".encode()
        return self.check(data, typ, value, code=code, line=title, loc=loc, **kw)

    def check(self, data, typ, value, line=LIST, **kw):  # the stored quote is the title, not a body line
        return super().check(data, typ, value, line=line, **kw)

    def test_loc_forms(self):
        self.assertEqual(vq.own_title_loc("page title"), (None,))
        self.assertEqual(vq.own_title_loc("page title and line 7"), (7,))
        for loc in ("title", "og:title", "page title, line 7", "line 2 and title", None):
            self.assertIsNone(vq.own_title_loc(loc))

    def test_title_with_model_and_type(self):
        self.assertEqual(self.own("Acme Glide AZ4002 Upright Vacuum | Acme", "upright", "Upright Vacuum"), [])
        self.assertEqual(self.own("Acme Glide® 105 Vac Robot + AutoDock™ Dock", "robot", "Vac Robot", code="Glide 105"), [])
        self.assertEqual(self.own("Acme VortexOne Cordless Stick Vacuum", "stick", "Stick Vacuum", code="VortexOne"), [])

    def test_a_longer_name_is_another_model(self):
        for title in ("Acme AZ4002-4H Upright Vacuum", "Acme AZ4002 Pro Upright Vacuum", "Acme AZ4002+ Upright Vacuum",
                      "Acme AZ4002W Upright Vacuum", "Acme AZ4002 Gen 2 Upright Vacuum", "Acme AZ4002 / AZ4004 Upright Vacuum"):
            self.assertTrue(any("exact model" in f for f in self.own(title, "upright", "Upright Vacuum")), title)
        self.assertTrue(self.own("Acme Glide® 105 Combo Robot", "robot", "Combo Robot", code="Glide 105"))
        self.assertTrue(self.own("Acme Big VortexOne Stick Vacuum", "stick", "Stick Vacuum", code="VortexOne"))

    def test_names_exactly(self):
        for title, code, ok in (("Acme PowerDash Pet Compact Carpet Cleaner", "PowerDash Pet+", False), ("Acme PowerDash Pet+ Carpet Cleaner", "PowerDash Pet+", True),
                                ("Acme PowerDash Pet Plus Carpet Cleaner", "PowerDash Pet+", True), ("Acme PowerDash Pet+ Carpet Cleaner", "PowerDash Pet", False),
                                ("Acme Glide Combo® j9+ Robot", "Glide Combo", False), ("Acme Glide Combo® Robot", "Glide Combo", True),
                                ("Wet Dry Vacuum AZ4002 - Acme", "AZ4002", True), ("Wet Dry Vacuum AZ4002-Acme", "AZ4002", False),
                                ("Wet Dry Vacuum AZ4002 - Acme Pro", "AZ4002", False), ("Wet Dry Vacuum AZ4002 - Other", "AZ4002", False),
                                ("Acme F25 LT Wet Vacuum", "F25", False), ("Acme F25 ACE Wet Vacuum", "F25", False), ("Acme S8 MaxV Robot", "S8", False),
                                ("Acme S8 HEPA Robot", "S8", True), ("Upright Vacuum 1009E | Acme", "1009E", True)):
            self.assertIs(vq.names_exactly(title, code, "acme"), ok, (title, code))

    def test_a_title_can_prove_the_model_number(self):
        def check(title, code="AZ4002", h1=None, quote=None, kind="oem_web"):
            data, fails = page(h1 or title, "Hello.").replace(b"<h1>", f"<title>{title}</title><h1>".encode()), []
            doc = {"kind": "model", "id": "acme-x", "brand": "acme", "model_number": {"v": code}}
            catalog = {"acme": [("acme-x", code), ("acme-y", "AZ4000"), ("acme-z", "AZ5000")]}
            vq._own_title_names_model(doc, "model_number", {"v": code, "quote": quote or title}, data, catalog, kind, fails)
            return [f[2] for f in fails]
        self.assertEqual(check("Glide Eco AZ4002", h1="Glide Eco"), [])
        self.assertEqual(check("Glide AZ4002", h1="Glide4002"), [])  # the machine's name run together with its number
        for title in ("Glide AZ4002 Pro", "Glide AZ4002C", "Glide", "AZ40023"):
            self.assertTrue(check(title), title)
        self.assertEqual(check("Glide AZ4002", h1="AZ4000"), ["a title of the page names another model"])
        self.assertEqual(check("Glide AZ4002", h1="Glide AZ5000"), ["a title of the page names another model"])
        self.assertEqual(check("Glide AZ4002", quote="AZ4002"), ["quote is not a title of the page"])
        self.assertEqual(check("Glide AZ4002", kind="retailer_listing"), ["page title rule needs the maker's own product page"])

    def test_nickname(self):
        for title, ok in (("Henry200", True), ("Henry 200 HEPA", True), ("Hetty200", False), ("Henry160", False), ("Henry", False), ("Henry200 Pro", False)):
            self.assertIs(vq.nickname(title, "Henry HVR200", ["HVR200"]), ok, title)

    def test_another_title_with_another_model(self):
        got = self.own("Acme AZ4002 Upright Vacuum", "upright", "Upright Vacuum", extra="<meta property='og:title' content='Acme AZ4000 Upright Vacuum'>")
        self.assertTrue(any("names another model" in f for f in got), got)

    def test_type(self):
        self.assertTrue(any("does not name the type" in f for f in self.own("Acme AZ4002 Upright Vacuum", "stick", "Upright Vacuum")))
        self.assertTrue(any("value is not in the title" in f for f in self.own("Acme AZ4002 Upright Vacuum", "upright", "Stick")))
        self.assertTrue(any("does not name the type" in f for f in self.own("Acme AZ4002 Upright Vacuum Filter", "upright", "Upright Vacuum")))
        shop, wet = "It suits garage and workshop messes", "Acme AZ4002 Wet/Dry Vacuum"
        self.assertTrue(any("also fits wet_clean" in f for f in self.own(wet, "wet_dry", "Wet/Dry Vacuum", more=(shop,))))
        n = vq.extract_lines(f"<html><head><title>{wet}</title></head><body><h1>{wet}</h1><p>{shop}</p></body></html>".encode()).index(shop) + 1
        self.assertEqual(self.own(wet, "wet_dry", "Wet/Dry Vacuum", more=(shop,), loc=f"page title and line {n}"), [])
        self.assertTrue(self.own(wet, "wet_clean", "Wet/Dry Vacuum", more=(shop,), loc=f"page title and line {n}"))

    def test_a_menu_line_settles_nothing(self):
        wet, shop = "Acme AZ4002 Wet/Dry Vacuum", "It suits garage and workshop messes"
        data = f"<html><head><title>{wet}</title></head><body><p>{shop}</p><h1>{wet}</h1><p>{shop} too</p></body></html>".encode()
        n = vq.extract_lines(data).index(shop) + 1
        self.assertEqual((vq.heading_line(data), vq.heading_line(b"%PDF-1.4"), vq.heading_line(b"<p>No heading.</p>")), (n + 1, 0, 0))
        for line, bad in ((n, True), (n + 2, False)):
            fails = []
            doc = {"kind": "model", "id": "acme-x", "brand": "acme", "type": "wet_dry", "model_number": {"v": "AZ4002"}}
            node = {"v": "Wet/Dry Vacuum", "quote": wet, "loc": f"page title and line {line}"}
            vq._own_title_type_basis(doc, "type_basis", node, data, vq.extract_lines(data), {}, "oem_web", fails)
            self.assertEqual(any("above the page's own heading" in f[2] for f in fails), bad, fails)

    def test_only_the_makers_own_page(self):
        for kind in ("retailer_listing", "oem_manual"):
            self.assertTrue(any("own product page" in f for f in self.own("Acme AZ4002 Upright Vacuum", "upright", "Upright Vacuum", source_type=kind)))

    def test_the_quote_must_be_a_title(self):
        data = page("Acme Vacuums", "Acme AZ4002 Upright Vacuum")
        self.bad("not a title", data, "upright", "Upright Vacuum", line="Acme AZ4002 Upright Vacuum", loc="page title")


for _name in [n for n in dir(TitleType) if n.startswith("test_")]:  # run these once, in TitleType
    setattr(OwnTitle, _name, None)


if __name__ == "__main__":
    sys.exit(run())
