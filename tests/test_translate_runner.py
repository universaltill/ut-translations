"""The scheduled AI translator (ut-docs#7500) end to end against a fake
Weblate on 127.0.0.1 and a fake model adapter. Nothing here talks to
translate.universaltill.com or api.anthropic.com, and no Keychain is read."""

import contextlib
import glob
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))

import bulk_locale  # noqa: E402
import review_model  # noqa: E402
import translate_runner as tr  # noqa: E402
import upload_translations  # noqa: E402
from bundle_fixtures import make_repo  # noqa: E402
from test_review_runner import ReviewFake  # noqa: E402

TOKEN = "translator-token"
ACCOUNTS = {
    "tr-claude": {"model": "claude", "role": "translator"},
    "tr-gemini": {"model": "gemini", "role": "translator"},
    "rv-codex": {"model": "codex", "role": "reviewer"},
    "rv-claude": {"model": "claude", "role": "reviewer"},
    "boot": {"model": "owner-bootstrap", "role": "reviewer"},
}
ACCOUNT = "tr-claude"


class Fake(ReviewFake):
    """ReviewFake that answers /units/ without a token (public read) and
    records the Authorization header of every request."""

    def __init__(self):
        super().__init__()
        self.auth = []


def serve(fake):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _do(self, method):
            auth = self.headers.get("Authorization")
            fake.auth.append((method, self.path, auth))
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            if method != "GET" and auth != f"Token {TOKEN}":
                code, out = 401, {"detail": "Invalid token."}
            else:
                code, out = fake.handle(method, self.path, body)
            data = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._do("GET")

        def do_PATCH(self):
            self._do("PATCH")

        def do_POST(self):
            self._do("POST")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    fake.port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class FakeAdapter:
    """Answers each batch from `answers` {english: translation}."""

    def __init__(self, answers, model="anthropic/claude-opus-5-5"):
        self.answers, self.model_id, self.calls = answers, model, []
        self.model = model.split("/", 1)[1]

    def complete(self, system, user):
        self.calls.append((system, user))
        doc = json.loads(user.split("\n", 1)[1])
        out = [{"id": u["id"], "text": self.answers.get(u["source"], u["source"])} for u in doc["units"]]
        return json.dumps({"translations": out}), self.model_id


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = make_repo(self.tmp.name, "0" * 40, ACCOUNTS)
        self.out = os.path.join(self.tmp.name, "run")
        self.fake = Fake()
        self.srv = serve(self.fake)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        env = {"WEBLATE_URL": self.fake.base(), "UTT_NO_KEYCHAIN": "1"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for var in (tr.TOKEN_ENV, "ANTHROPIC_API_KEY", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
            os.environ.pop(var, None)

    def unit(self, key, source, area="sale", lang="fr", target="", state=0, flags="", **kw):
        uid = self.fake.add_unit(area, lang, key, source, target, state=state, **kw)
        self.fake.changes.setdefault((area, lang), [])
        for u in self.fake.units[(area, lang)]:
            if u["id"] == uid:
                u["flags"] = flags
        return uid

    def run_cli(self, *argv):
        err, out = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            code = tr.main(list(argv))
        self.stderr, self.stdout = err.getvalue(), out.getvalue()
        return code

    def export(self, *extra, lang="fr"):
        code = self.run_cli("export", "--lang", lang, "--repo", self.repo, "--out", self.out, *extra)
        self.assertEqual(code, 0, self.stderr)

    def units_json(self):
        with open(os.path.join(self.out, "units.json"), encoding="utf-8") as f:
            return json.load(f)["units"]

    def translate(self, answers, model="anthropic/claude-opus-5-5"):
        adapter = FakeAdapter(answers, model)
        with mock.patch.object(tr, "make_adapter", lambda: adapter):
            code = self.run_cli("translate", "--out", self.out)
        self.assertEqual(code, 0, self.stderr)
        return adapter

    def apply(self, *extra, account=ACCOUNT, token=True):
        env = {tr.TOKEN_ENV: TOKEN} if token else {}
        with mock.patch.dict(os.environ, env):
            return self.run_cli("apply", "--out", self.out, "--repo", self.repo, "--account", account,
                                "--write-interval", "0", *extra)

    def patches(self):
        return [w for w in self.fake.writes if w[0] == "PATCH"]

    def audit(self):
        with open(os.path.join(self.out, "audit.jsonl"), encoding="utf-8") as f:
            return [json.loads(line) for line in f]


class Export(Case):
    def test_export_excludes_legal_and_plural_and_translated(self):
        self.unit("pos.total", "Total")                                           # in
        self.unit("receipt.vat", "VAT included", area="receipts-and-legal")       # component
        self.unit("pos.items", "%d items", labels=["legal"])                      # weblate label
        self.unit("pos.link", "See help", state=30, target="Voir")                # translated
        plural = self.unit("pos.name", "Hello {name}")
        for u in self.fake.units[("sale", "fr")]:
            if u["id"] == plural:
                u["source"] = ["one", "other"]
        meta = os.path.join(self.repo, "meta", "sale.json")
        with open(meta, encoding="utf-8") as f:
            doc = json.load(f)
        doc["pos.short"] = {"explanation": "", "flags": "", "labels": ["legal"], "lines": ["main"]}
        with open(meta, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        self.unit("pos.short", "Pay")                                             # meta label
        self.export()
        self.assertEqual([u["key"] for u in self.units_json()], ["pos.total"])

    def test_legal_component_is_excluded_without_any_legal_label(self):
        # The component alone excludes: no meta label, no Weblate label.
        meta = os.path.join(self.repo, "meta", "receipts-and-legal.json")
        with open(meta, "w", encoding="utf-8") as f:
            json.dump({"receipt.vat": {"explanation": "", "flags": "", "labels": [], "lines": ["main"]}}, f)
        self.unit("receipt.vat", "VAT included", area="receipts-and-legal")
        self.unit("pos.total", "Total")
        self.export()
        self.assertEqual([u["key"] for u in self.units_json()], ["pos.total"])
        self.assertEqual(self.units_json()[0]["component"], "sale")

    def test_export_is_anonymous(self):
        self.unit("pos.total", "Total")
        self.export()
        self.assertTrue(self.fake.auth)
        self.assertEqual({a for _, _, a in self.fake.auth}, {None})

    def test_export_carries_context_and_batches(self):
        self.unit("pos.short", "Pay", flags="max-length:6")
        self.export()
        (u,) = self.units_json()
        self.assertEqual(u["max_length"], 6)
        self.assertEqual((u["component"], u["source"], u["flags"]), ("sale", "Pay", "max-length:6"))
        (batch,) = glob.glob(os.path.join(self.out, "batches", "*.json"))
        with open(batch, encoding="utf-8") as f:
            doc = json.load(f)
        self.assertEqual(doc["units"][0]["id"], u["id"])
        self.assertIn("batch_digest", doc)

    def test_export_keeps_codes_without_model(self):
        self.unit("pos.total", "EAN-13")
        self.export()
        self.assertTrue(self.units_json()[0]["keep"])

    def test_export_stops_at_the_limit_and_batches_of_40(self):
        for i in range(45):
            self.unit(f"k.{i}", f"Text {i}")
        self.export("--limit", "42")
        self.assertEqual(len(self.units_json()), 42)
        self.assertEqual(len(glob.glob(os.path.join(self.out, "batches", "*.json"))), 2)

    def test_limit_above_the_maximum_is_refused(self):
        self.assertEqual(self.run_cli("export", "--lang", "fr", "--repo", self.repo, "--out", self.out,
                                      "--limit", str(tr.MAX_LIMIT + 1)), 2)

    def test_bad_language_code_is_refused(self):
        self.assertEqual(self.run_cli("export", "--lang", "../x", "--repo", self.repo, "--out", self.out), 2)


class Apply(Case):
    def prepare(self, key="pos.total", source="Total", flags="", answers=None, **kw):
        uid = self.unit(key, source, flags=flags, **kw)
        self.export()
        self.translate(answers or {source: "Total FR"})
        return uid

    def test_dry_run_writes_nothing(self):
        self.prepare()
        self.assertEqual(self.apply(token=False), 0, self.stderr)
        self.assertEqual(self.fake.writes, [])
        with open(os.path.join(self.out, "summary.md"), encoding="utf-8") as f:
            self.assertIn("pos.total", f.read())
        self.assertEqual(self.audit()[0]["status"], "would_write")

    def test_write_saves_needs_review_never_approved(self):
        uid = self.prepare()
        self.assertEqual(self.apply("--write"), 0, self.stderr)
        self.assertEqual([(m, p, b) for m, p, b in self.patches()],
                         [("PATCH", f"/api/units/{uid}/", {"target": ["Total FR"], "state": 20})])
        self.assertEqual(self.audit()[0]["status"], "written")

    def test_apply_body_state_is_20(self):
        self.assertEqual(upload_translations.patch_body("x"), {"target": ["x"], "state": 20})
        with self.assertRaises(ValueError):
            upload_translations.patch_body("x", 30)
        self.prepare()
        self.apply("--write")
        for _, _, body in self.patches():
            self.assertEqual(body["state"], 20)

    def test_placeholder_change_is_not_saved(self):
        self.prepare("pos.name", "Hello {name}", flags='placeholders:"{name}"',
                     answers={"Hello {name}": "Bonjour {nom}"})
        self.assertEqual(self.apply("--write"), 0, self.stderr)
        self.assertEqual(self.patches(), [])
        (a,) = self.audit()
        self.assertEqual(a["status"], "dropped")
        self.assertIn("placeholders", a["reason"])

    def test_over_max_length_is_dropped(self):
        self.prepare("pos.short", "Pay", flags="max-length:12", answers={"Pay": "Payer maintenant!"})
        self.apply("--write")
        self.assertEqual(self.patches(), [])
        self.assertIn("max_length", self.audit()[0]["reason"])

    def test_kept_codes_are_written_as_they_are(self):
        uid = self.prepare("pos.total", "EAN-13")
        self.assertEqual(self.apply("--write"), 0, self.stderr)
        self.assertEqual(self.patches()[0][2], {"target": ["EAN-13"], "state": 20})
        self.assertEqual(self.patches()[0][1], f"/api/units/{uid}/")

    def test_stale_unit_is_skipped(self):
        uid = self.prepare()
        for u in self.fake.units[("sale", "fr")]:
            if u["id"] == uid:
                u.update(target=["Somebody else"], state=20)
        self.apply("--write")
        self.assertEqual(self.patches(), [])
        self.assertEqual(self.audit()[0]["status"], "stale")

    def test_tampered_batch_digest_drops_the_batch(self):
        self.prepare()
        (d,) = glob.glob(os.path.join(self.out, "drafts", "*.json"))
        with open(d, encoding="utf-8") as f:
            doc = json.load(f)
        doc["batch_digest"] = "0" * 64
        with open(d, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        self.apply("--write")
        self.assertEqual(self.patches(), [])

    def test_unit_labelled_legal_after_the_export_is_not_written(self):
        # Review finding (ADR-0160): legality is re-checked at write time, on
        # the fresh unit and the checked-out meta, not only at export.
        uid = self.prepare()
        for u in self.fake.units[("sale", "fr")]:
            if u["id"] == uid:
                u["labels"] = [{"name": "legal"}]
        self.assertEqual(self.apply("--write"), 0, self.stderr)
        self.assertEqual(self.patches(), [])
        self.assertEqual(self.audit()[0]["status"], "dropped")
        self.assertIn("legal", self.audit()[0]["reason"])

    def test_meta_legal_label_blocks_the_write(self):
        self.prepare()
        meta = os.path.join(self.repo, "meta", "sale.json")
        with open(meta, encoding="utf-8") as f:
            doc = json.load(f)
        doc.setdefault("pos.total", {})["labels"] = ["legal"]
        with open(meta, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        self.apply("--write")
        self.assertEqual(self.patches(), [])
        self.assertIn("legal", self.audit()[0]["reason"])

    def test_a_draft_for_an_unexported_id_is_ignored(self):
        self.prepare()
        (d,) = glob.glob(os.path.join(self.out, "drafts", "*.json"))
        with open(d, encoding="utf-8") as f:
            doc = json.load(f)
        doc["translations"].append({"id": 99999, "text": "evil"})
        with open(d, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        self.apply("--write")
        self.assertEqual(len(self.patches()), 1)

    def test_max_writes_caps_the_run(self):
        for i in range(3):
            self.unit(f"k.{i}", f"Text {i}")
        self.export()
        self.translate({})
        self.apply("--write", "--max-writes", "2")
        self.assertEqual(len(self.patches()), 2)


class Refusals(Case):
    def prepare(self, model="anthropic/claude-opus-5-5"):
        self.unit("pos.total", "Total")
        self.export()
        self.translate({"Total": "Total FR"}, model)

    def assertRefused(self, code, why):
        self.assertEqual(code, 2, self.stderr)
        self.assertEqual(self.fake.writes, [])
        self.assertIn(why, self.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.out, "audit.jsonl")) or
                        os.path.exists(os.path.join(self.out, "summary.md")))

    def test_same_family_is_refused(self):
        self.prepare()
        self.assertRefused(self.apply("--write", account="tr-gemini"), "family")

    def test_drafts_by_another_family_are_refused(self):
        self.prepare(model="gemini/gemini-2.5-pro")
        self.assertRefused(self.apply("--write"), "family")

    def test_unregistered_or_reviewer_account_refused(self):
        self.prepare()
        self.assertRefused(self.apply("--write", account="nobody"), "not registered")
        self.assertRefused(self.apply("--write", account="rv-codex"), "not a translator")

    def test_no_other_family_reviewer_refused(self):
        self.prepare()
        with open(os.path.join(self.repo, "config", "ai-accounts.json"), "w") as f:
            json.dump({"accounts": {k: v for k, v in ACCOUNTS.items() if k not in ("rv-codex",)}}, f)
        self.assertRefused(self.apply("--write"), "reviewer")

    def test_write_without_a_token_is_refused(self):
        self.prepare()
        self.assertRefused(self.apply("--write", token=False), tr.TOKEN_ENV)

    def test_schedule_disabled_writes_nothing(self):
        self.prepare()
        self.assertRefused(self.apply("--write", "--event", "schedule", "--enabled", ""), "AI_TRANSLATE_ENABLED")
        self.assertEqual([m for m, *_ in self.fake.auth if m != "GET"], [])

    def test_schedule_enabled_writes(self):
        self.prepare()
        self.assertEqual(self.apply("--write", "--event", "schedule", "--enabled", "true"), 0, self.stderr)
        self.assertEqual(len(self.patches()), 1)


class Translate(Case):
    def test_no_api_key_fails_without_writing(self):
        self.unit("pos.total", "Total")
        self.export()
        self.assertEqual(self.run_cli("translate", "--out", self.out), 1)
        self.assertIn("no Anthropic API key", self.stderr)

    def test_prompt_carries_context_and_translates_nothing_for_codes(self):
        self.unit("pos.short", "Pay", flags="max-length:6")
        self.unit("pos.total", "EAN-13")
        self.export()
        adapter = self.translate({"Pay": "Payer"})
        self.assertEqual(len(adapter.calls), 1)
        self.assertIn("max_length", adapter.calls[0][1])
        self.assertNotIn("EAN-13", adapter.calls[0][1])

    def test_model_error_is_recorded_and_stops_after_five(self):
        for i in range(6):
            self.unit(f"k.{i}", f"Text {i}")
        # one component, 6 units: force 1 unit per batch via a tiny batch size
        self.export("--batch-size", "1")

        class Boom:
            model = "x"

            def __init__(self):
                self.n = 0

            def complete(self, system, user):
                self.n += 1
                raise review_model.ModelError("HTTP 500")
        b = Boom()
        with mock.patch.object(tr, "make_adapter", lambda: b):
            self.assertEqual(self.run_cli("translate", "--out", self.out), 1)
        self.assertEqual(b.n, tr.MAX_CONSECUTIVE_FAILURES)


class OutputProblem(unittest.TestCase):
    def test_translate_one_uses_output_problem(self):
        self.assertIsNone(bulk_locale.output_problem("Pay {n}", "Payer {n}", "", "Latn"))
        self.assertIn("placeholders", bulk_locale.output_problem("Pay {n}", "Payer", "", "Latn"))
        self.assertIn("chatter", bulk_locale.output_problem("Pay", "Sure, here is the translation", "", "Latn"))
        self.assertIn("untranslated", bulk_locale.output_problem("Pay", "Pay", "", "Arab"))
        seen = []
        with mock.patch.object(bulk_locale, "output_problem", lambda *a: seen.append(a) or None):
            text, why = bulk_locale.translate_one(lambda m: "Payer", "fr", {"source": ["Pay"], "flags": "f"}, "Latn")
        self.assertEqual((text, why), ("Payer", None))
        self.assertEqual(seen, [("Pay", "Payer", "f", "Latn")])


class Plan(Case):
    def plan(self, *argv):
        out = os.path.join(self.tmp.name, "gh_out")
        open(out, "w").close()
        with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": out}):
            code = self.run_cli("plan", "--repo", self.repo, *argv)
        with open(out, encoding="utf-8") as f:
            kv = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
        return code, kv

    def test_schedule_uses_the_variable(self):
        code, kv = self.plan("--event", "schedule", "--langs", "fr,es")
        self.assertEqual(code, 0, self.stderr)
        self.assertEqual((json.loads(kv["langs"]), kv["write"], kv["limit"]), (["fr", "es"], "true", "200"))

    def test_schedule_with_no_languages_does_nothing(self):
        code, kv = self.plan("--event", "schedule", "--langs", "")
        self.assertEqual((code, kv["langs"]), (0, "[]"))

    def test_bad_codes_and_source_language_are_refused(self):
        self.assertEqual(self.plan("--event", "schedule", "--langs", "fr,../x")[0], 2)
        self.assertEqual(self.plan("--event", "schedule", "--langs", "en")[0], 2)
        self.assertEqual(self.plan("--event", "workflow_dispatch", "--lang", "en")[0], 2)

    def test_dispatch_defaults_to_a_dry_run_and_checks_the_limit(self):
        code, kv = self.plan("--event", "workflow_dispatch", "--lang", "fr", "--write", "false", "--limit", "")
        self.assertEqual((code, json.loads(kv["langs"]), kv["write"], kv["limit"]), (0, ["fr"], "false", "200"))
        code, kv = self.plan("--event", "workflow_dispatch", "--lang", "fr", "--write", "true", "--limit", "50")
        self.assertEqual((kv["write"], kv["limit"]), ("true", "50"))
        self.assertEqual(self.plan("--event", "workflow_dispatch", "--lang", "fr", "--limit", "1001")[0], 2)
        self.assertEqual(self.plan("--event", "workflow_dispatch", "--lang", "fr", "--limit", "abc")[0], 2)
        self.assertEqual(self.plan("--event", "workflow_dispatch", "--lang", "fr", "--write", "yes")[0], 2)
        self.assertEqual(self.plan("--event", "workflow_dispatch", "--lang", "")[0], 2)


if __name__ == "__main__":
    unittest.main()
