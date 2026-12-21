import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import weblate_check_cleanup as w  # noqa: E402

N = w.NNBSP


def unit(uid, lang, src, tgt, comp="sale", state=30):
    return {"id": uid, "language_code": lang, "source": [src], "target": [tgt],
            "context": "k.x", "state": state, "previous_source": "",
            "translation": "https://translate.universaltill.com/api/translations/universal-till/%s/%s/" % (comp, lang)}


class FakeClient:
    """In-memory stand-in for Client: no network, no token."""

    def __init__(self, units, checks=None, suggestions=None):
        self.by_id = {u["id"]: dict(u) for u in units}
        self.checks = checks or {}
        self.suggestions = suggestions or {}
        self.calls = []

    def units(self, q):
        m = re.fullmatch(r"language:(\S+)(?: AND check:(\S+))?", q)
        lang, chk = m.group(1), m.group(2)
        if chk:
            return [dict(u) for u in self.checks.get(chk, []) if u["language_code"] == lang]
        return [dict(u) for u in self.by_id.values() if u["language_code"] == lang]

    def call(self, method, url, body=None):
        self.calls.append((method, url, body))
        m = re.fullmatch(r"/api/units/(\d+)/(suggestions/)?", url)
        uid = int(m.group(1))
        if m.group(2):
            if method == "GET":
                return {"results": self.suggestions.get(uid, [])}
            return {}
        if method == "PATCH":
            self.by_id[uid].update(body)
        return dict(self.by_id[uid])


class Placeholders(unittest.TestCase):
    def test_equal(self):
        self.assertTrue(w.placeholders_equal("%d of %s", "%s de %d"))
        self.assertTrue(w.placeholders_equal("{{.Name}} x {0}", "x {{.Name}} {0}"))
        self.assertTrue(w.placeholders_equal("%[1]d/%[2]d", "%[2]d sur %[1]d"))

    def test_mismatch(self):
        self.assertFalse(w.placeholders_equal("%d", "%s"))
        self.assertFalse(w.placeholders_equal("%d%%", "%d %"))
        self.assertFalse(w.placeholders_equal("{name}", ""))

    def test_prose_percent_is_not_a_verb(self):
        self.assertTrue(w.placeholders_equal("19%, 7%, 5.5% or 0%", "19 %, 7 %, 5,5 % ou 0 %"))


class EndStop(unittest.TestCase):
    def test_fr_strips_added_period(self):
        self.assertEqual(w.fix_end_stop("fr", "Category not found", "Catégorie introuvable."),
                         "Catégorie introuvable")

    def test_fr_adds_missing_period(self):
        self.assertEqual(w.fix_end_stop("fr", "Offline?.", "Hors ligne"), "Hors ligne.")

    def test_fr_abbreviation_kept(self):
        self.assertIsNone(w.fix_end_stop("fr", "Max", "Trop long, max."))

    def test_zh_adds_fullwidth_stop(self):
        self.assertEqual(w.fix_end_stop("zh_Hans", "No promotions yet.", "暂无促销"), "暂无促销。")

    def test_zh_already_punctuated(self):
        self.assertIsNone(w.fix_end_stop("zh_Hans", "Gone.", "已删除）"[:-1] + "？"))

    def test_ms_adds_period(self):
        self.assertEqual(w.fix_end_stop("ms", "Use at most %s characters.", "Maks. %s aksara"),
                         "Maks. %s aksara.")

    def test_other_languages_untouched(self):
        for lang in ("de", "es", "pt", "tr", "ar", "fa"):
            self.assertIsNone(w.fix_end_stop(lang, "Disc.", "Rabatt"))

    def test_ellipsis_is_not_a_stop(self):
        self.assertIsNone(w.fix_end_stop("fr", "Loading...", "Chargement…"))

    def test_trailing_only(self):
        self.assertTrue(w.trailing_only_diff("Ab.", "Ab"))
        self.assertFalse(w.trailing_only_diff("Ab.", "Ac"))


class Spacing(unittest.TestCase):
    def test_inserts(self):
        self.assertEqual(w.fix_fr_spacing("%d ont été ignorés:"), "%d ont été ignorés" + N + ":")
        self.assertEqual(w.fix_fr_spacing("Type:"), "Type" + N + ":")
        self.assertEqual(w.fix_fr_spacing("%s: choisissez"), "%s" + N + ": choisissez")

    def test_keeps_existing_space_and_times(self):
        self.assertIsNone(w.fix_fr_spacing("Marché : non"))
        self.assertIsNone(w.fix_fr_spacing("à 12:30 sur http://x"))
        self.assertIsNone(w.fix_fr_spacing("Quoi" + N + "?"))

    def test_idempotent(self):
        once = w.fix_fr_spacing("Quoi?")
        self.assertIsNone(w.fix_fr_spacing(once))


class Normalisation(unittest.TestCase):
    def test_nnbsp_equals_nbsp(self):
        self.assertTrue(w.same_text("a" + N + ":", "a\u00a0:"))
        self.assertFalse(w.same_text("a:", "a\u00a0:"))


META = {
    "sale": {"k.x": {"labels": []}, "k.legal": {"labels": ["legal"]}},
    "receipts-and-legal": {"k.x": {"labels": []}},
}


def keyed(u, key):
    u["context"] = key
    return u


class Legal(unittest.TestCase):
    def test_exclusion(self):
        # Legality comes from the `legal` label in meta/<component>.json by
        # unit context (review 2026-12-20 SHOULD-FIX), not a legal_ids file.
        self.assertTrue(w.is_legal(unit(1, "fr", "a", "b", comp="receipts-and-legal"), META))
        self.assertTrue(w.is_legal(keyed(unit(5, "fr", "a", "b"), "k.legal"), META))
        self.assertFalse(w.is_legal(unit(6, "fr", "a", "b"), META))

    def test_unknown_key_or_component_fails_closed(self):
        self.assertTrue(w.is_legal(keyed(unit(7, "fr", "a", "b"), "k.gone"), META))
        self.assertTrue(w.is_legal(unit(8, "fr", "a", "b", comp="newcomp"), META))
        self.assertTrue(w.is_legal(unit(9, "fr", "a", "b"), {}))

    def test_real_meta_legal_keys_outside_receipts(self):
        meta = w.load_meta(os.path.join(os.path.dirname(__file__), ".."))
        self.assertIn("legal", meta["common"]["notice.read.banner"]["labels"])
        u = unit(10, "fr", "a", "b", comp="common")
        self.assertTrue(w.is_legal(keyed(u, "notice.read.banner"), meta))
        self.assertNotIn("areas", meta)
        self.assertNotIn("source", meta)

    def test_manual_entry_on_legal_unit_is_class_h(self):
        u = unit(30165, "ms", "Assistant:", "Pembantu Sembang")
        self.assertEqual(w.propose(u, "end_colon", True), ("Pembantu:", "H"))

    def test_collect_placeholder_manual_on_legal_unit_is_class_h(self):
        u = keyed(unit(28082, "fr", "Downloading… %d%%", "Téléchargement de la mise à jour… %d %",
                       comp="settings"), "k.legal")
        items = w.collect(FakeClient([u]), ["fr"], {"settings": {"k.legal": {"labels": ["legal"]}}})
        self.assertEqual([(i["check"], i["cls"]) for i in items], [("placeholders", "H")])

    def test_collect_legal_key_outside_receipts_is_suggestion(self):
        u = keyed(unit(11, "fr", "Cancel", "Annuler."), "k.legal")
        client = FakeClient([u], checks={"end_stop": [u]})
        items = w.collect(client, ["fr"], META)
        self.assertEqual([(i["check"], i["cls"]) for i in items], [("end_stop", "H")])

    def test_legal_is_proposal_class_h_never_a(self):
        u = unit(1, "fr", "Cancel", "Annuler.", comp="receipts-and-legal")
        new, cls = w.propose(u, "end_stop", True)
        self.assertEqual((new, cls), ("Annuler", "H"))
        new, cls = w.propose(unit(2, "fr", "Cancel", "Annuler."), "end_stop", False)
        self.assertEqual((new, cls), ("Annuler", "A"))

    def test_manual_drift_is_skipped(self):
        u = unit(30165, "ms", "Assistant:", "something else entirely")
        self.assertEqual(w.propose(u, "end_colon", False), (None, "drift"))
        u = unit(30165, "ms", "Assistant:", "Pembantu Sembang")
        self.assertEqual(w.propose(u, "end_colon", False), ("Pembantu:", "A"))

    def test_manual_texts_keep_placeholders(self):
        for uid, (chk, old, new) in w.MANUAL.items():
            if chk == "placeholders":
                continue
            self.assertTrue(w.placeholders_equal(old, new), uid)

    def test_zpaper_proposals_fit(self):
        limits = {33753: 20, 33765: 20, 33767: 30, 33774: 31, 34044: 42, 34050: 30, 34057: 31}
        for uid, lim in limits.items():
            self.assertLessEqual(len(w.ZPAPER_SHORTER[uid]), lim, uid)
        self.assertLessEqual(len(w.MANUAL[28167][2]), 60)


class AuditAndLog(unittest.TestCase):
    def test_audit_flags_mismatch_only(self):
        ok = unit(1, "fr", "%d items", "%d articles")
        bad = unit(2, "fr", "%d%%", "%d %")
        empty = unit(3, "fr", "%d", "")
        got = w.audit_units({"fr": [ok, bad, empty]})
        self.assertEqual([g[1] for g in got], [2])

    def test_log_resume(self):
        import tempfile
        d = tempfile.mkdtemp()
        p = os.path.join(d, "sub", "r.jsonl")
        log = w.Log(p)
        self.assertFalse(log.has(1, "edit", "end_stop"))
        log.write(w.record(unit(1, "fr", "A.", "A"), "end_stop", "A", "edit", "A.", "A", 30, 20, "x"))
        self.assertTrue(w.Log(p).has(1, "edit", "end_stop"))

    def test_apply_aborts_on_placeholder_break(self):
        u = unit(9, "fr", "%d x", "%d y")
        with self.assertRaises(SystemExit):
            w.apply_items(None, [{"unit": u, "check": "end_stop", "new": "%s y", "cls": "A"}],
                          w.Log(os.devnull + ".none"), False)

    def test_dry_run_counts_without_client(self):
        u = unit(9, "fr", "%d x.", "%d y")
        st, err = w.apply_items(None, [{"unit": u, "check": "end_stop", "new": "%d y.", "cls": "A"}],
                                w.Log("/nonexistent/none.jsonl"), False)
        self.assertEqual(st["edit_fr_A"], 1)
        self.assertEqual(err, [])


class Apply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = w.Log(os.path.join(self.tmp.name, "r.jsonl"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_needs_editing_unit_is_not_promoted(self):
        # Review 2026-12-20 #4: PATCHing state 20 on a needs-editing (10)
        # unit would promote it. Skipped, nothing written.
        u = unit(9, "fr", "Cancel", "Annuler.", state=10)
        c = FakeClient([u])
        st, err = w.apply_items(c, [{"unit": u, "check": "end_stop", "new": "Annuler", "cls": "A"}],
                                self.log, True)
        self.assertEqual([x for x in c.calls if x[0] != "GET"], [])
        self.assertEqual(st["skipped_needs_editing"], 1)
        self.assertEqual(err, [])

    def test_translated_unit_is_edited_to_20(self):
        u = unit(9, "fr", "Cancel", "Annuler.", state=30)
        c = FakeClient([u])
        st, err = w.apply_items(c, [{"unit": u, "check": "end_stop", "new": "Annuler", "cls": "A"}],
                                self.log, True)
        self.assertIn(("PATCH", "/api/units/9/", {"target": ["Annuler"], "state": 20}), c.calls)
        self.assertEqual(st["edit_fr_A"], 1)

    def test_existing_suggestion_matched_by_equality_not_substring(self):
        # NIT 7: a suggestion target given as a string "Annuler la vente"
        # contains "Annuler" but is not the same suggestion.
        u = unit(9, "fr", "Cancel", "Annuler.", comp="receipts-and-legal")
        u["has_suggestion"] = True
        c = FakeClient([u], suggestions={9: [{"target": "Annuler la vente"}]})
        w.apply_items(c, [{"unit": u, "check": "end_stop", "new": "Annuler", "cls": "H"}], self.log, True)
        self.assertIn(("POST", "/api/units/9/suggestions/", {"target": ["Annuler"]}), c.calls)

    def test_same_suggestion_is_not_posted_twice(self):
        u = unit(9, "fr", "Cancel", "Annuler.", comp="receipts-and-legal")
        u["has_suggestion"] = True
        for existing in (["Annuler"], "Annuler"):
            c = FakeClient([u], suggestions={9: [{"target": existing}]})
            st, _ = w.apply_items(c, [{"unit": u, "check": "end_stop", "new": "Annuler", "cls": "H"}],
                                  self.log, True)
            self.assertEqual([x for x in c.calls if x[0] == "POST"], [], existing)
            self.assertEqual(st["skipped_already"], 1)


class Main(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.repo = self.tmp.name
        os.makedirs(os.path.join(d, "meta"))
        with open(os.path.join(d, "meta", "sale.json"), "w") as f:
            json.dump({"k.x": {"labels": []}}, f)

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, argv, client):
        out = io.StringIO()
        with mock.patch.object(w, "Client", return_value=client), contextlib.redirect_stdout(out):
            rc = w.main(argv + ["--repo", self.repo, "--log", os.path.join(self.repo, "log.jsonl"),
                                "--langs", "fr"])
        return rc, out.getvalue()

    def test_apply_refuses_when_audit_mismatch_outside_manual(self):
        # Review 2026-12-20 #5: the docstring promises an audit gate.
        bad = unit(9, "fr", "%d items", "%s articles")
        fixable = unit(10, "fr", "Cancel", "Annuler.")
        c = FakeClient([bad, fixable], checks={"end_stop": [fixable]})
        rc, out = self.run_main(["apply", "--execute"], c)
        self.assertEqual(rc, 1)
        self.assertEqual([x for x in c.calls if x[0] != "GET"], [])
        self.assertIn("audit gate", out)

    def test_apply_proceeds_when_only_manual_placeholder_ids_mismatch(self):
        manual = unit(28082, "fr", "Downloading… %d%%", "Téléchargement de la mise à jour… %d %")
        c = FakeClient([manual])
        rc, _ = self.run_main(["apply", "--execute"], c)
        self.assertEqual(rc, 0)
        self.assertEqual(c.by_id[28082]["target"], ["Téléchargement de la mise à jour… %d %%"])

    def test_execute_rejected_outside_apply(self):
        # NIT 9.
        for cmd in ("plan", "audit", "counts", "sheet"):
            c = FakeClient([])
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(io.StringIO()), \
                    contextlib.redirect_stdout(io.StringIO()), mock.patch.object(w, "Client", return_value=c):
                w.main([cmd, "--execute", "--langs", "fr"])
            self.assertEqual(cm.exception.code, 2, cmd)
            self.assertEqual(c.calls, [], cmd)


class RunLog(unittest.TestCase):
    def test_shipped_log_has_only_unit_records(self):
        # NIT 8: no code path writes a summary record; the log holds what
        # apply_items writes and nothing else.
        p = os.path.join(os.path.dirname(__file__), "..", "docs", "check-cleanup", "2026-11-04-run1.jsonl")
        with open(p, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                self.assertIsNotNone(json.loads(line).get("unit_id"), "line %d" % n)


if __name__ == "__main__":
    unittest.main()
