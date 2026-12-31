#!/usr/bin/env python3
"""Unit tests for tools/manual_models.py: a cited manual must cover the page's exact model."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import manual_models as mm

FILE = "https://cdn.acme.example/guides/US/User%20Guide%20-%204275%20Series.pdf"


def web(link=FILE, model="4275F"):
    return f'<h1>Acme HydroScrub {model}</h1><a href="{link}">User Guide</a>'.encode(), [f"Acme HydroScrub {model}", "User Guide"]


class ManualModels(unittest.TestCase):
    def problem(self, manual, page=None, code="4275F", kind="oem_web", checked=frozenset(), url=FILE, doc_type="oem_manual"):
        reg = {"guide": {"url": url, "source_type": doc_type}, "page": {"url": "https://acme.example/p", "source_type": kind}}
        docs = {"guide": (b"%PDF-1.4", manual), "page": page}
        doc = {"kind": "model", "id": "acme-x", "sources": ["guide", "page"]}
        return mm.problem(doc, "guide", reg, docs.get, [code], checked)

    def test_a_manual_that_prints_the_model_counts(self):
        self.assertIsNone(self.problem(["MODELS 4275, 4275F"]))
        self.assertIsNone(self.problem(["Model: pure one air"], code="PURE ONE AIR"))

    def test_a_series_manual_counts_only_through_the_makers_link(self):
        self.assertIsNone(self.problem(["4275 SERIES"], web()))
        self.assertIn("no cited maker page", self.problem(["4275 SERIES"]))
        self.assertIn("no cited maker page", self.problem(["4275 SERIES"], web(link="https://cdn.acme.example/guides/US/4270.pdf")))
        self.assertIn("no cited maker page", self.problem(["4275 SERIES"], web(model="4275"), code="4275F"))
        self.assertIn("no cited maker page", self.problem(["4275 SERIES"], web(), kind="retailer_listing"))

    def test_the_link_alone_is_not_enough(self):
        # BISSELL's page for 3418 links to a guide for 34152, and 3837 to one for 3839.
        for code, printed in (("3418", "MODEL 34152"), ("3837", "3839 Series"), ("NEU280", "NEU180, NEU182A, NEU188 series"), ("4275F", "User guide")):
            self.assertIn("never prints", self.problem([printed], web(model=code), code=code))

    def test_what_counts_as_a_suffix(self):
        for code, printed in (("DCV501HB", "DCV501"), ("CMCVH003D1", "CMCVH003"), ("NEN110A", "NEN110 series"), ("RSQ1.6", "RSQ1"), ("BB1200DB-2", "BB1200DB"), ("35151", "3515 and 3518 SERIES")):
            self.assertIsNone(self.problem([printed], web(model=code), code=code), code)
        self.assertIn("never prints", self.problem(["3515"], web(model="35151"), code="35151"))  # a digit needs the word series
        self.assertIn("never prints", self.problem(["V8"], web(model="V8B"), code="V8B"))  # too short to tell machines apart

    def test_addresses_are_compared_without_query_scheme_or_archive(self):
        archived = "https://web.archive.org/web/20261106120000id_/" + FILE + "?v=17"
        self.assertIsNone(self.problem(["4275 SERIES"], web(), url=archived))
        data = b'<script>{"url":"https:\\/\\/cdn.acme.example\\/guides\\/US\\/User%20Guide%20-%204275%20Series.pdf"}</script>'
        self.assertIsNone(self.problem(["4275 SERIES"], (data, ["4275F"])))

    def test_a_picture_cover_needs_an_entry(self):
        self.assertIn("never prints", self.problem(["Instruction manual"]))
        self.assertIsNone(self.problem(["Instruction manual"], checked={("acme-x", "guide")}))
        self.assertIn("never prints", self.problem(["Instruction manual"], checked={("acme-y", "guide")}))

    def test_only_maker_documents_are_judged(self):
        self.assertIsNone(self.problem(["Fits most machines"], doc_type="retailer_listing"))

    def test_the_code_in_a_manual_whose_name_is_a_picture(self):
        row = " Model" + " " * 30 + "DEX61-P"
        manual = ["Instruction Manual", row, "Rated Input     20 V", " Model" + " " * 30 + "CH2497D"]
        page = lambda title="DEEBOT X9 PRO OMNI Robot Vacuum", files=(FILE,): (
            f"<title>{title}</title>{''.join(f'<a href={chr(34)}{x}{chr(34)}>pdf</a>' for x in files)}".encode(), [title])

        def linked(alias="DEX61-P", quote=row, web_page=None, code="DEEBOT X9 PRO OMNI", kind="oem_web", lines=manual):
            reg = {"guide": {"url": FILE, "source_type": "oem_manual"}, "page": {"url": "https://acme.example/p", "source_type": kind}}
            docs = {"guide": (b"%PDF-1.4", lines), "page": web_page or page()}
            return mm.linked_model_row({"brand": "ecovacs", "model_number": {"v": code}, "sources": ["guide", "page"]}, "guide", reg, docs.get, alias, quote)

        self.assertTrue(linked())
        self.assertFalse(linked("CH2497D", manual[3]))  # the dock's own row comes second
        self.assertFalse(linked("DEX61"))
        self.assertFalse(linked(quote=row.strip()))
        self.assertFalse(linked(code="DEEBOT X9"))
        self.assertFalse(linked(web_page=page("DEEBOT X9 PRO PLUS Robot Vacuum")))
        self.assertFalse(linked(web_page=page(files=())))
        self.assertFalse(linked(web_page=page(files=(FILE, "https://cdn.acme.example/other.pdf"))))
        self.assertFalse(linked(kind="retailer_listing"))


def run():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run())
