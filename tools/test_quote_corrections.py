"""The two narrow exceptions in verify_quotes.py: marking a value doubtful, and correcting a machine type."""
import copy, hashlib, os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_quotes as V

HTML = b"<html><body><p>Model No. ZX9</p><p>12 lbs</p><p>The pod turns this upright vac into a portable one.</p></body></html>"


def model(**kw):
    c = lambda v, q, loc: {"v": v, "src": "acme-page", "loc": loc, "quote": q, "conf": "high"}
    return {"kind": "model", "id": "acme-zx9", "brand": "acme", "name": "Acme ZX9", "type": "handheld", "sources": ["acme-page"],
            "model_number": c("ZX9", "Model No. ZX9", "line 1"), "specs": {"weight_lb": c("12", "12 lbs", "line 2")}, **kw}


def run(doc, base, bytes_=HTML, members=None, strict=False):
    fails = []
    reg = {"acme-page": {"sha256": hashlib.sha256(HTML).hexdigest(), "source_type": "oem_web"}}
    with patch.object(V, "evidence_bytes", lambda sha, cache: bytes_):
        V.check_page(doc, reg, {}, fails, base, {"acme": [("acme-zx9", "ZX9")]}, strict_dom=strict, members=members)
    return fails


def doubt(doc, note="Doubtful: too heavy."):
    d = copy.deepcopy(doc); d["specs"]["weight_lb"].update(conf="low", note=note); return d


BASIS = {"v": "Upright", "src": "acme-page", "loc": "lines 1 and 3", "quote": "Model No. ZX9", "conf": "high"}


class LongerNames(unittest.TestCase):
    def test_a_longer_model_is_not_this_one(self):
        others = ["L40 Ultra Gen 2", "L40 Ultra CE", "L40s Ultra", "S8+", "3836A"]
        for text, own, bad in (("L40 Ultra Gen2", "L40 Ultra", True), ("Dreame L40 Ultra Gen 2 Robot Vacuum", "L40 Ultra", True),
                               ("Dreame L40 Ultra Robot Vacuum", "L40 Ultra", False), ("L40 Ultra / L40 Ultra Gen 2", "L40 Ultra", False),
                               ("L40 Ultra Gen 2", "L40 Ultra Gen 2", False), ("Roborock S8+", "S8", True), ("MODELS 3832, 3836", "3836", False),
                               ("Dreame Robot Vacuum", "L40 Ultra", False)):
            self.assertEqual(V.only_longer_name(text, [own], [o for o in others if o != own]), bad, text)

    def test_the_model_number_quote_is_checked(self):
        doc, page = model(), b"<html><body><p>Model No. ZX9 Pro</p><p>12 lbs</p></body></html>"
        doc["model_number"]["quote"] = "Model No. ZX9 Pro"
        fails = []
        with patch.object(V, "evidence_bytes", lambda sha, cache: page):
            V.check_page(doc, {"acme-page": {"sha256": "0" * 64, "source_type": "oem_web"}}, {}, fails, None,
                         {"acme": [("acme-zx9", "ZX9"), ("acme-zx9-pro", "ZX9 Pro")]})
        self.assertIn(("acme-zx9", "model_number", "quote names a longer model, not this one"), [tuple(f) for f in fails])


class DoubtfulOnly(unittest.TestCase):
    def test_marking_a_value_needs_no_source_bytes(self):
        base = model()
        for strict in (False, True):
            self.assertEqual(run(doubt(base), base, None, strict=strict), [])

    def test_any_other_change_gets_the_full_check(self):
        base = model()
        changes = {
            "value": lambda d: d["specs"]["weight_lb"].update(v="9"),
            "quote": lambda d: d["specs"]["weight_lb"].update(quote="9 lbs"),
            "loc": lambda d: d["specs"]["weight_lb"].update(loc="line 9"),
            "unit added": lambda d: d["specs"]["weight_lb"].update(unit="lb"),
            "new spec": lambda d: d["specs"].update(cord_length_ft=dict(d["model_number"])),
            "removed spec": lambda d: d.update(specs={}),
            "name": lambda d: d.update(name="Other"),
            "source": lambda d: d["sources"].append("acme-new"),
            "another note": lambda d: d["model_number"].update(note="hi"),
        }
        for name, change in changes.items():
            d = doubt(base); change(d)
            self.assertFalse(V.downgrade_only(d, base), name)
            self.assertTrue(run(d, base, None), name)

    def test_the_mark_itself_must_be_complete_and_one_way(self):
        base = model()
        for note in ("", "Looks odd", "Doubtful:", "Doubtful: "):
            self.assertFalse(V.downgrade_only(doubt(base, note), base), note)
        self.assertFalse(V.downgrade_only(base, doubt(base)))      # raising confidence
        self.assertFalse(V.downgrade_only(doubt(base), doubt(base, "Doubtful: old")))  # rewording
        self.assertFalse(V.downgrade_only(base, base))
        self.assertFalse(V.downgrade_only(doubt(base), None))      # new page


class TypeCorrection(unittest.TestCase):
    def test_evidenced_type_can_be_corrected(self):
        self.assertEqual(run(model(type="upright", type_basis=BASIS), model()), [])

    def test_type_stays_locked_without_passing_evidence(self):
        lost = ("acme-zx9", "type", "lost type handheld")
        self.assertIn(lost, run(model(type="upright"), model()))
        self.assertIn(lost, run(model(type="canister", type_basis=BASIS), model()))
        self.assertIn(lost, run(model(type="upright", type_basis={**BASIS, "loc": "lines 1 and 2"}), model()))
        self.assertIn(lost, run(model(type="upright", type_basis=BASIS), model(), None))
        self.assertIn(lost, run(model(type="upright", type_basis=BASIS), model(type_basis=BASIS)))
        d = model(type_basis=BASIS); d.pop("type")
        self.assertIn(lost, run(d, model()))

    def test_subtype_stays_locked(self):
        self.assertIn(("acme-zx9", "subtype", "lost subtype portable"),
                      run(model(type="upright", subtype="commercial", type_basis=BASIS), model(subtype="portable")))

    def test_corrected_page_drops_a_subtype_its_new_type_does_not_allow(self):
        fixed = model(type="upright", type_basis=BASIS); lost = lambda s: ("acme-zx9", "subtype", f"lost subtype {s}")
        self.assertEqual(run(fixed, model(subtype="mattress")), [])
        self.assertIn(lost("commercial"), run(fixed, model(subtype="commercial")))      # upright allows it, so it stays
        self.assertIn(lost("mattress"), run(model(), model(subtype="mattress")))         # type not corrected
        self.assertIn(lost("mattress"), run(model(type="upright"), model(subtype="mattress")))  # no evidence
        fam = lambda t, **kw: {"kind": "family", "id": "acme-fam", "brand": "acme", "type": t, "models": ["acme-zx9"], **kw}
        members = {"acme-zx9": fixed, "_corrected": {"acme-zx9"}}
        self.assertEqual(run(fam("upright"), fam("handheld", subtype="mattress"), members=members), [])

    def test_family_follows_only_its_corrected_models(self):
        fam = lambda t, *ids: {"kind": "family", "id": "acme-fam", "brand": "acme", "type": t, "models": list(ids)}
        good = model(type="upright", type_basis=BASIS); lost = [("acme-fam", "type", "lost type handheld")]
        members = {"acme-zx9": good}
        self.assertEqual(run(good, model(), members=members), [])
        self.assertEqual(run(fam("upright", "acme-zx9"), fam("handheld", "acme-zx9"), members=members), [])
        self.assertEqual(run(fam("stick", "acme-zx9"), fam("handheld", "acme-zx9"), members=members), lost)
        self.assertEqual(run(fam("upright", "acme-zx9", "acme-b"), fam("handheld", "acme-zx9", "acme-b"), members={**members, "acme-b": model(id="acme-b")}), lost)
        self.assertEqual(run(fam("upright", "acme-zx9"), fam("handheld", "acme-zx9"), members={"acme-zx9": good}), lost)
        self.assertEqual(run(fam("upright"), fam("handheld"), members=members), lost)


if __name__ == "__main__":
    unittest.main()
