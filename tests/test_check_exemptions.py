import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import check_exemptions as ce  # noqa: E402


def entry(**kw):
    e = {"key": "a.b", "component": "sale", "check": "same", "reason": "brand", "ticket": "universaltill/ut-docs#5415"}
    e.update(kw)
    return e


class Validate(unittest.TestCase):
    def test_valid_entry_normalises_check_and_keeps_locales(self):
        out = ce.validate([entry(check="multiple_capital", locales=["de"])])
        self.assertEqual(out[0]["check"], "multiple-capital")
        self.assertEqual(ce.flag_for("end_stop"), "ignore-end-stop")

    def test_rejects_bad_entries(self):
        for bad in (
            [entry(reason="")],
            [entry(ticket="5415")],
            [entry(check="placeholders")],  # hard rule, never exemptable
            [entry(check="max-length")],
            [entry(check="icu_message_format")],
            [entry(extra="x")],
            [entry(locales=[])],
            [entry(), entry()],  # duplicate
            {"not": "a list"},
            ["str"],
        ):
            with self.assertRaises(ce.ExemptionError, msg=bad):
                ce.validate(bad)

    def test_missing_field(self):
        e = entry()
        del e["ticket"]
        with self.assertRaises(ce.ExemptionError):
            ce.validate([e])

    def test_missing_file_is_empty(self):
        self.assertEqual(ce.load("/nonexistent/check-exemptions.json"), [])

    def test_load_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.json")
            with open(p, "w") as f:
                json.dump([entry(component="*")], f)
            self.assertEqual(len(ce.load(p)), 1)


class Flags(unittest.TestCase):
    def test_flags_for_component_and_wildcard(self):
        es = ce.validate([entry(), entry(check="end_stop"), entry(component="*", check="ellipsis"),
                          entry(component="other", check="duplicate")])
        self.assertEqual(ce.flags_for(es, "sale", "a.b"), ["ignore-ellipsis", "ignore-end-stop", "ignore-same"])
        self.assertEqual(ce.flags_for(es, "sale", "x"), [])

    def test_merge_and_compare_ignore_order_and_quotes(self):
        base = 'placeholders:"%s":"a, b", max-length:5'
        merged = ce.merge_flags(base, ["ignore-same"])
        self.assertEqual(merged, base + ", ignore-same")
        self.assertEqual(ce.merge_flags(merged, ["ignore-same"]), merged)
        self.assertTrue(ce.same_flags('max-length:5,placeholders:"%s":"a, b",ignore-same', merged))
        self.assertFalse(ce.same_flags(base, merged))
        self.assertEqual(ce.merge_flags("", ["ignore-same"]), "ignore-same")


class ShippedConfig(unittest.TestCase):
    """The real config/check-exemptions.json against this repo's meta."""

    def setUp(self):
        self.entries = ce.load()
        self.meta = {}
        for fn in os.listdir(os.path.join(REPO, "meta")):
            if fn.endswith(".json") and fn != "areas.json":
                with open(os.path.join(REPO, "meta", fn), encoding="utf-8") as f:
                    self.meta[fn[:-5]] = json.load(f)

    def test_every_key_exists_in_its_component(self):
        for e in self.entries:
            comps = self.meta if e["component"] == "*" else {e["component"]: self.meta.get(e["component"], {})}
            self.assertTrue(any(e["key"] in m for m in comps.values()), f"{e['component']}:{e['key']} not in meta")

    def test_no_legal_key_is_exempted_before_owner_approval(self):
        pending = os.path.join(REPO, "docs", "check-cleanup", "legal-exemptions-pending.json")
        for e in self.entries:
            comps = self.meta if e["component"] == "*" else {e["component"]: self.meta.get(e["component"], {})}
            for name, m in comps.items():
                row = m.get(e["key"])
                if row:
                    self.assertNotIn("legal", row["labels"], f"{name}:{e['key']} is legal; goes in {pending}")
                    self.assertNotEqual(name, "receipts-and-legal", f"{e['key']} is in receipts-and-legal")

    def test_reused_and_multiple_capital_only_per_non_legal_key(self):
        # Review 2026-12-20: these two used to be silenced component-wide;
        # now they are allowed per key only, and never on a legal key.
        self.assertIn("reused", ce.EXEMPTABLE)
        self.assertIn("multiple-capital", ce.EXEMPTABLE)
        for e in self.entries:
            if e["check"] not in ("reused", "multiple-capital"):
                continue
            comps = self.meta if e["component"] == "*" else {e["component"]: self.meta.get(e["component"], {})}
            for name, m in comps.items():
                row = m.get(e["key"])
                if row:
                    self.assertNotIn("legal", row["labels"], f"{name}:{e['key']} {e['check']}")
                    self.assertNotEqual(name, "receipts-and-legal", f"{e['key']} {e['check']}")

    def test_hard_rule_checks_never_exempted(self):
        for e in self.entries:
            self.assertNotIn(e["check"], ("placeholders", "max-length", "icu-message-format"))


if __name__ == "__main__":
    unittest.main()
