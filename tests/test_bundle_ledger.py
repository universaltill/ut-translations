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
import zipfile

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


MAIN = "c" * 40
OLD = "b" * 40


class FakeGitHub:
    """The five reads `fetch` makes. Every field can be bent by a test."""

    def __init__(self, tag="de", channel="stable"):
        self.name = f"live-bundle-{tag}-{channel}"
        self.artifacts, self.runs, self.zips = [], {}, {}
        self.compare = {OLD: "ahead", MAIN: "identical"}

    def add(self, run_id, doc, created="2026-12-26T10:00:00Z", member="de.json", expired=False, sha=OLD, **run):
        aid = run_id * 10
        self.artifacts.append({"id": aid, "name": self.name, "created_at": created, "expired": expired,
                               "size_in_bytes": 500, "workflow_run": {"id": run_id}})
        self.runs[run_id] = {"id": run_id, "path": ".github/workflows/publish-bundle.yml", "event": "workflow_dispatch",
                             "head_branch": "main", "head_sha": sha,
                             "head_repository": {"full_name": "o/r"}, **run}
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(member, doc if isinstance(doc, str) else json.dumps(doc))
        self.zips[aid] = buf.getvalue()

    def json(self, path):
        if path.startswith("repos/o/r/actions/artifacts?"):
            q = dict(p.split("=") for p in path.split("?")[1].split("&"))
            assert q["name"] == self.name, path
            n, page = int(q["per_page"]), int(q.get("page", 1))
            return {"total_count": len(self.artifacts), "artifacts": self.artifacts[n * (page - 1):n * page]}
        if path == "repos/o/r/git/ref/heads/main":
            return {"object": {"sha": MAIN}}
        if path.startswith("repos/o/r/actions/runs/"):
            return self.runs[int(path.rsplit("/", 1)[1])]
        if path.startswith("repos/o/r/compare/"):
            base, head = path.rsplit("/", 1)[1].split("...")
            assert head == MAIN
            return {"status": self.compare.get(base, "diverged")}
        raise AssertionError(path)

    def bytes(self, path):
        return self.zips[int(path.split("/")[-2])]


def ledger_doc(approved=3890, version="2.20261224.6834", run_id=5, tag="de", channel="stable"):
    return {"schema": 1, "plugin_id": f"com.universaltill.language-{tag}", "locale": tag,
            "channels": {channel: {"version": version, "approved_count": approved, "key_count": 6218,
                                   "source_commit": "a" * 40, "published_at": "2026-12-24T01:53:54Z",
                                   "run_id": run_id}}}


class Fetch(unittest.TestCase):
    """The build's floor comes from the last publish run's own artifact, which
    only a run of main's publish-bundle.yml can have made (ut-docs#6442)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = self.tmp.name
        self.gh = FakeGitHub()
        self.seed(3729, "2.20261030.4354")

    def seed(self, approved, version):
        os.makedirs(os.path.join(self.repo, "live-bundles"), exist_ok=True)
        with open(os.path.join(self.repo, "live-bundles", "de.json"), "w") as f:
            json.dump(ledger_doc(approved, version, 1), f)

    def fetch(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            changed = bl.fetch(self.repo, self.gh, "o/r", "de", "stable")
        entry, why = bl.live_entry(self.repo, "de", "stable")
        self.assertEqual(why, "")
        return changed, entry["approved_count"], err.getvalue()

    def test_the_last_publish_run_wins_over_the_committed_seed(self):
        self.gh.add(5, ledger_doc())
        self.assertEqual(self.fetch()[:2], (True, 3890))

    def test_without_an_artifact_the_committed_seed_stands(self):
        changed, n, err = self.fetch()
        self.assertEqual((changed, n), (False, 3729))
        self.assertIn("no usable", err)

    def test_the_newest_artifact_is_used(self):
        self.gh.add(4, ledger_doc(3800, "2.20261223.1", 4), created="2026-12-23T10:00:00Z")
        self.gh.add(6, ledger_doc(3900, "2.20261225.1", 6), created="2026-12-25T10:00:00Z")
        self.gh.add(5, ledger_doc(3850, "2.20261224.1", 5), created="2026-12-24T10:00:00Z")
        self.assertEqual(self.fetch()[:2], (True, 3900))

    def test_a_rerun_of_an_old_run_does_not_become_the_newest(self):
        # "Re-run jobs" uploads again under the old run id, with a new date.
        self.gh.add(4, ledger_doc(3800, "2.20261223.1", 4), created="2026-12-26T23:00:00Z")
        self.gh.add(6, ledger_doc(3900, "2.20261225.1", 6), created="2026-12-25T10:00:00Z")
        self.assertEqual(self.fetch()[:2], (True, 3900))

    def test_every_page_of_artifacts_is_read(self):
        for run_id in range(1, 101):
            self.gh.add(run_id, ledger_doc(100 + run_id, "2.20261223.1", run_id), expired=True)
        self.gh.add(101, ledger_doc(3900, "2.20261225.1", 101))
        self.assertEqual(self.fetch()[:2], (True, 3900))

    def test_a_newer_committed_entry_is_kept(self):
        self.seed(4000, "2.20261226.1")
        self.gh.add(5, ledger_doc())
        self.assertEqual(self.fetch()[:2], (False, 4000))

    def test_an_artifact_of_any_other_run_is_ignored(self):
        cases = {
            "another workflow": {"path": ".github/workflows/evil.yml"},
            "a pull request (a fork may call its branch main)": {"event": "pull_request"},
            "a push": {"event": "push"},
            "another branch": {"head_branch": "weblate/translations"},
            "another repository": {"head_repository": {"full_name": "evil/r"}},
            "a deleted repository": {"head_repository": None},
            # a tag called `main` has head_branch "main" too
            "a commit that is not on main": {"sha": "e" * 40},
        }
        for name, bend in cases.items():
            self.gh = FakeGitHub()
            self.gh.add(5, ledger_doc(1), **bend)
            changed, n, err = self.fetch()
            self.assertEqual((changed, n), (False, 3729), name)
            self.assertIn("ignored", err, name)

    def test_a_forged_newer_artifact_does_not_hide_the_real_one(self):
        self.gh.add(5, ledger_doc())
        self.gh.add(9, ledger_doc(1, "2.20261226.9", 9), created="2026-12-26T23:00:00Z", event="push")
        self.assertEqual(self.fetch()[:2], (True, 3890))

    def test_expired_artifacts_are_skipped(self):
        self.gh.add(5, ledger_doc(), expired=True)
        self.assertEqual(self.fetch()[:2], (False, 3729))

    def test_a_trusted_run_with_a_bad_entry_stops_the_build(self):
        for name, args in {"bad json": ("{nope", {}), "other language": (ledger_doc(tag="pt"), {}),
                           "other run": (ledger_doc(run_id=77), {}), "other channel": (ledger_doc(channel="beta"), {}),
                           "no count": (ledger_doc(approved=0), {}),
                           "other member": (ledger_doc(), {"member": "../de.json"})}.items():
            self.gh = FakeGitHub()
            self.gh.add(5, args[0], **args[1])
            with self.assertRaises(bl.LedgerError, msg=name):
                self.fetch()

    def test_other_channels_of_the_seed_are_kept(self):
        path = os.path.join(self.repo, "live-bundles", "de.json")
        doc = ledger_doc(3729, "2.20261030.4354", 1)
        doc["channels"]["beta"] = dict(doc["channels"]["stable"], approved_count=12)
        with open(path, "w") as f:
            json.dump(doc, f)
        self.gh.add(5, ledger_doc())
        self.fetch()
        self.assertEqual(bl.live_entry(self.repo, "de", "beta")[0]["approved_count"], 12)

    def test_cli_asks_github_only_for_a_language_with_a_floor(self):
        os.makedirs(os.path.join(self.repo, "config"))
        with open(os.path.join(ROOT, "config", "bundles.json")) as f, \
                open(os.path.join(self.repo, "config", "bundles.json"), "w") as g:
            g.write(f.read())
        calls = []

        class Boom:
            def json(self, path):
                calls.append(path)
                raise bl.LedgerError("HTTP 500")

        def run(code):
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                return bl.main(["fetch", "--locale", code, "--channel", "stable", "--repo", self.repo,
                                "--github-repo", "o/r"], github=Boom())
        self.assertEqual((run("fr"), calls), (0, []))
        # GitHub not answering is a failure, never "no live bundle"
        self.assertEqual(run("de"), 2)
        self.assertEqual(len(calls), 1)


class Seeds(unittest.TestCase):
    def test_seed_entries(self):
        # live-bundles/ holds the seeds the floor falls back to when no publish
        # run's artifact is left (ut-docs#6442). Pin the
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
