"""The live-bundle ledger and the min_coverage floor measured against it
(ut-docs#7499). No network, no Weblate, no universal-till checkout: the
Builder is driven with a language list and `publish_problems` directly."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(__file__))

import build_bundle as bb  # noqa: E402
import bundle_ledger as bl  # noqa: E402
from bundle_fixtures import language_rows  # noqa: E402

LIVE = {"version": "2.20261116.77033", "approved_count": 3997, "key_count": 4080}


def info(approved, keys=5451):
    return {"approved_count": approved, "key_count": keys}


def report(tag="es", approved=3997, publishable=True, version="2.20261201.100"):
    return {"plugin_id": f"com.universaltill.language-{tag}", "locale": tag, "version": version,
            "publishable": publishable,
            "bundle_json": {"approved_count": approved, "key_count": 4100, "source_commit": "a" * 40,
                            "generated_at": "2026-12-01T10:00:00Z"}}


class Floor(unittest.TestCase):
    def builder(self, code="es"):
        return bb.Builder(ROOT, code, None, None, languages=language_rows(), scans=False)

    def test_floor_uses_live_count_when_english_grows(self):
        # English grew to 5451 keys; the old rule wants 5178, the live floor is 3797.15
        self.assertEqual(self.builder().publish_problems(info(3946), LIVE), [])

    def test_floor_boundary(self):
        b = self.builder()
        self.assertEqual(b.publish_problems(info(3798), LIVE), [])
        self.assertEqual(len(b.publish_problems(info(3797), LIVE)), 1)

    def test_floor_refuses_half_of_live(self):
        (p,) = self.builder().publish_problems(info(1998), LIVE)
        for want in ("1998", "3997", "2.20261116.77033", "min_coverage"):
            self.assertIn(want, p)

    def test_without_live_the_old_english_rule_applies(self):
        (p,) = self.builder().publish_problems(info(3946), None)
        self.assertIn("3946/5451 strings is below min_coverage", p)

    def test_empty_bundle_refused_even_with_ledger(self):
        problems = self.builder().publish_problems(info(0), LIVE)
        self.assertTrue(any("no approved strings" in p for p in problems))

    def test_no_floor_without_min_coverage_ignores_ledger(self):
        self.assertEqual(self.builder("ar").publish_problems(info(5), LIVE), [])

    def test_dropped_keys_publish_when_total_meets_the_floor(self):
        self.assertEqual(self.builder().publish_problems(info(4300, keys=6000), LIVE), [])

    def test_floor_never_exceeds_what_english_allows_when_english_shrinks(self):
        # Review finding: English cleaned up to 3700 keys; the live floor
        # 0.95 x 3997 = 3797.15 is above the key count, so no bundle could ever
        # publish again. The floor is measured against the smaller of the two.
        self.assertEqual(self.builder().publish_problems(info(3600, keys=3700), LIVE), [])
        (p,) = self.builder().publish_problems(info(3400, keys=3700), LIVE)
        self.assertIn("3400", p)


class Ledger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = self.tmp.name

    def write(self, tag, text):
        os.makedirs(os.path.join(self.repo, "live-bundles"), exist_ok=True)
        with open(os.path.join(self.repo, "live-bundles", f"{tag}.json"), "w") as f:
            f.write(text)

    def entry(self, **kw):
        doc = {"schema": 1, "plugin_id": "com.universaltill.language-es", "locale": "es",
               "channels": {"stable": dict(LIVE, source_commit="b" * 40, published_at="2026-11-16T21:23:53Z",
                                           run_id=1)}}
        doc.update(kw)
        return json.dumps(doc)

    def test_live_entry_reads_it(self):
        self.write("es", self.entry())
        e, why = bl.live_entry(self.repo, "es", "stable")
        self.assertEqual((e["approved_count"], e["version"], why), (3997, "2.20261116.77033", ""))

    def test_live_entry_misses_say_why(self):
        self.assertEqual(bl.live_entry(self.repo, "es", "stable"), (None, "no ledger file"))
        self.write("es", self.entry())
        self.assertEqual(bl.live_entry(self.repo, "es", "beta"), (None, "no beta entry"))
        self.write("es", "{not json")
        e, why = bl.live_entry(self.repo, "es", "stable")
        self.assertIsNone(e)
        self.assertTrue(why.startswith("unreadable:"), why)

    def test_bad_entries_are_refused(self):
        cases = {"locale": self.entry(locale="pt"), "schema": self.entry(schema=2)}
        for n in (0, -1, "9", True):
            doc = json.loads(self.entry())
            doc["channels"]["stable"]["approved_count"] = n
            cases[f"approved_count {n!r}"] = json.dumps(doc)
        doc = json.loads(self.entry())
        doc["channels"]["stable"]["version"] = "latest"
        cases["version"] = json.dumps(doc)
        for name, text in cases.items():
            self.write("es", text)
            e, why = bl.live_entry(self.repo, "es", "stable")
            self.assertIsNone(e, name)
            self.assertTrue(why.startswith("bad entry:"), (name, why))

    def test_path_rejects_traversal(self):
        for bad in ("../x", "es/../../x", "", "ES", "e", "es.json"):
            with self.assertRaises(bl.LedgerError, msg=bad):
                bl.path_for(self.repo, bad)
        self.assertTrue(bl.path_for(self.repo, "pt-br").endswith(os.path.join("live-bundles", "pt-br.json")))

    def test_record_writes_entry(self):
        self.assertTrue(bl.record(self.repo, report(), "stable", 77))
        with open(os.path.join(self.repo, "live-bundles", "es.json"), encoding="utf-8") as f:
            got = json.load(f)
        self.assertEqual(got, {"schema": 1, "plugin_id": "com.universaltill.language-es", "locale": "es",
                               "channels": {"stable": {"version": "2.20261201.100", "approved_count": 3997,
                                                       "key_count": 4100, "source_commit": "a" * 40,
                                                       "published_at": "2026-12-01T10:00:00Z", "run_id": 77}}})

    def test_record_is_idempotent(self):
        self.assertTrue(bl.record(self.repo, report(), "stable", 77))
        self.assertFalse(bl.record(self.repo, report(), "stable", 77))

    def test_record_keeps_other_channel(self):
        self.write("es", self.entry())
        self.assertTrue(bl.record(self.repo, report(approved=4000), "beta", 5))
        with open(os.path.join(self.repo, "live-bundles", "es.json")) as f:
            ch = json.load(f)["channels"]
        self.assertEqual(ch["stable"]["approved_count"], 3997)
        self.assertEqual(ch["beta"]["approved_count"], 4000)

    def test_record_refuses_unpublishable_report(self):
        with self.assertRaises(bl.LedgerError):
            bl.record(self.repo, report(publishable=False), "stable", 1)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "live-bundles")))

    def test_record_refuses_tag_mismatch_and_empty(self):
        r = report()
        r["plugin_id"] = "com.universaltill.language-pt"
        with self.assertRaises(bl.LedgerError):
            bl.record(self.repo, r, "stable", 1)
        with self.assertRaises(bl.LedgerError):
            bl.record(self.repo, report(approved=0), "stable", 1)
        with self.assertRaises(bl.LedgerError):
            bl.record(self.repo, report(), "nightly", 1)

    def test_cli_exit_codes_and_output(self):
        rp = os.path.join(self.repo, "report.json")
        out = os.path.join(self.repo, "gh_out")
        with open(rp, "w") as f:
            json.dump(report(), f)
        old = os.environ.get("GITHUB_OUTPUT")
        os.environ["GITHUB_OUTPUT"] = out
        try:
            args = ["record", "--report", rp, "--channel", "stable", "--run-id", "9", "--repo", self.repo]
            self.assertEqual(bl.main(args), 0)
            self.assertEqual(bl.main(args), 0)
            with open(out) as f:
                self.assertEqual(f.read().split(), ["changed=true", "changed=false"])
            with open(rp, "w") as f:
                json.dump(report(publishable=False), f)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(bl.main(args), 2)
        finally:
            if old is None:
                os.environ.pop("GITHUB_OUTPUT", None)
            else:
                os.environ["GITHUB_OUTPUT"] = old


class Seeds(unittest.TestCase):
    def test_seed_entries(self):
        # live-bundles/ is the real ledger: every publish rewrites it, so pin the
        # shape of the seeds, never their numbers or which locales exist yet (a publish on 2026-12-05 moved
        # es from 3997 to 3940 and turned this test red; ut-docs#7841).
        # Every language with a min_coverage needs one: without it the floor
        # falls back to today's English key count, which a language that is
        # already live can never reach again once English has grown, so no
        # publish succeeds and no publish can record the entry (de failed
        # every run from 2026-12-05 to 2026-12-23 that way; ut-docs#6442).
        with open(os.path.join(ROOT, "config", "bundles.json"), encoding="utf-8") as f:
            floored = sorted(c for c, spec in json.load(f)["overrides"].items() if spec.get("min_coverage"))
        self.assertEqual(floored, ["de", "es", "pt"])
        for tag in floored:
            e, why = bl.live_entry(ROOT, tag, "stable")
            self.assertEqual(why, "", tag)
            self.assertIsInstance(e["approved_count"], int, tag)
            self.assertGreater(e["approved_count"], 0, tag)
            self.assertRegex(e["version"], r"^\d+\.\d{8}\.\d+$", tag)


if __name__ == "__main__":
    unittest.main()
