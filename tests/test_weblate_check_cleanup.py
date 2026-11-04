import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import weblate_check_cleanup as w  # noqa: E402

N = w.NNBSP


def unit(uid, lang, src, tgt, comp="sale", state=30):
    return {"id": uid, "language_code": lang, "source": [src], "target": [tgt],
            "context": "k.x", "state": state, "previous_source": "",
            "translation": "https://translate.universaltill.com/api/translations/universal-till/%s/%s/" % (comp, lang)}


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


class Legal(unittest.TestCase):
    def test_exclusion(self):
        self.assertTrue(w.is_legal(1, "receipts-and-legal", set()))
        self.assertTrue(w.is_legal(5, "sale", {5}))
        self.assertFalse(w.is_legal(6, "sale", {5}))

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


if __name__ == "__main__":
    unittest.main()
