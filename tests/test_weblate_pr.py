"""tools/weblate_pr.py: Weblate's branch into one reviewable commit on top of
main (ut-docs#6442). Real git in a temp directory, no network.

What must hold: only `<known component>/<language>.json` reaches the commit;
anything else on Weblate's branch (a workflow, a tool, English, metadata, a
symlink) refuses the whole run; nothing of Weblate's history or authorship
is carried over."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import weblate_pr as wp  # noqa: E402

BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")


def git(repo, *args, env=None):
    e = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    e.update(env or {})
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, env=e)
    if r.returncode:
        raise AssertionError(f"git {' '.join(args)}: {r.stderr}")
    return r.stdout.strip()


def write(repo, rel, content):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content if isinstance(content, str) else json.dumps(content, indent=2, sort_keys=True) + "\n")


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", BOT[0])
        git(self.repo, "config", "user.email", BOT[1])
        write(self.repo, "meta/areas.json", {"common": {"name": "Common"}, "sale": {"name": "Sale"}})
        write(self.repo, "config/surfaces.json", {"schema": 1, "surfaces": {
            "website": {"component": "website"}, "cloud-admin": {"component": "cloud-admin"}}})
        write(self.repo, "common/en.json", {"a": "A"})
        write(self.repo, "sale/en.json", {"pos.a": "Pay", "pos.b": "Total %s"})
        write(self.repo, "sale/de.json", {"pos.a": "Zahlen"})
        write(self.repo, "website/en.json", {"w": "Web"})
        write(self.repo, "tools/x.py", "print(1)\n")
        write(self.repo, ".github/workflows/w.yml", "name: w\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "main")
        git(self.repo, "branch", "weblate")

    def weblate_commit(self, files, message="chore(l10n): translations from Weblate", delete=()):
        """A commit on the `weblate` branch as Weblate would make it."""
        git(self.repo, "checkout", "-q", "weblate")
        for rel, content in files.items():
            write(self.repo, rel, content)
        for rel in delete:
            os.remove(os.path.join(self.repo, rel))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message,
            env={"GIT_AUTHOR_NAME": "A Translator", "GIT_AUTHOR_EMAIL": "person@example.org",
                 "GIT_COMMITTER_NAME": "Weblate", "GIT_COMMITTER_EMAIL": "noreply@weblate.org"})
        git(self.repo, "checkout", "-q", "main")

    def build(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            try:
                changed = wp.build(self.repo, "main", "weblate")
            except wp.Refused as e:
                return None, str(e)
        return changed, err.getvalue()

    def head_files(self):
        return set(git(self.repo, "show", "--name-only", "--format=", "HEAD").splitlines())


class Build(Case):
    def test_translations_become_one_bot_commit_on_main(self):
        self.weblate_commit({"sale/de.json": {"pos.a": "Bezahlen", "pos.b": "Summe %s"},
                             "sale/fr.json": {"pos.a": "Payer"},
                             "website/pt_BR.json": {"w": "Web"}})
        tip = git(self.repo, "rev-parse", "--short=12", "weblate")
        main = git(self.repo, "rev-parse", "main")
        changed, _ = self.build()
        self.assertIs(changed, True)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD~1"), main)
        self.assertEqual(self.head_files(), {"sale/de.json", "sale/fr.json", "website/pt_BR.json"})
        self.assertEqual(git(self.repo, "log", "-1", "--format=%an|%ae|%cn|%ce"), "|".join(BOT + BOT))
        body = git(self.repo, "log", "-1", "--format=%B")
        self.assertIn(tip, body)
        # Nothing of Weblate's commit travels: no author, no message text.
        self.assertNotIn("person@example.org", git(self.repo, "log", "--format=%ae%n%ce%n%B", f"{main}..HEAD"))
        with open(os.path.join(self.repo, "sale/de.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"pos.a": "Bezahlen", "pos.b": "Summe %s"})

    def test_weblate_history_is_never_merged(self):
        self.weblate_commit({"sale/de.json": {"pos.a": "Bezahlen"}})
        main = git(self.repo, "rev-parse", "main")
        self.build()
        self.assertEqual(git(self.repo, "rev-list", "--count", f"{main}..HEAD"), "1")
        self.assertEqual(git(self.repo, "rev-list", "--merges", f"{main}..HEAD"), "")
        self.assertNotIn(git(self.repo, "rev-parse", "weblate"), git(self.repo, "rev-list", "HEAD").split())

    def test_nothing_new_is_no_commit(self):
        changed, _ = self.build()
        self.assertIs(changed, False)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "main"))

    def test_already_merged_content_is_no_commit(self):
        self.weblate_commit({"sale/de.json": {"pos.a": "Bezahlen"}})
        self.build()  # the commit lands on the checked-out main: "merged"
        changed, _ = self.build()
        self.assertIs(changed, False)

    def test_main_moving_on_does_not_revert_main(self):
        # Weblate's branch is behind main (English synced since): only what
        # Weblate changed since the common ancestor is taken.
        self.weblate_commit({"sale/de.json": {"pos.a": "Bezahlen"}})
        write(self.repo, "sale/en.json", {"pos.a": "Pay now", "pos.b": "Total %s", "pos.c": "New"})
        write(self.repo, "tools/x.py", "print(2)\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "sync")
        changed, _ = self.build()
        self.assertIs(changed, True)
        self.assertEqual(self.head_files(), {"sale/de.json"})
        with open(os.path.join(self.repo, "sale/en.json"), encoding="utf-8") as f:
            self.assertIn("pos.c", json.load(f))

    def test_main_changing_the_same_file_refuses_instead_of_reverting_it(self):
        # Weblate's branch is on an old base and main fixed the same file
        # since: copying Weblate's whole file would undo main's fix.
        self.weblate_commit({"sale/de.json": {"pos.a": "Bezahlen"}})
        write(self.repo, "sale/de.json", {"pos.a": "Zahlen", "pos.b": "Summe %s"})
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "fix on main")
        before = git(self.repo, "rev-parse", "HEAD")
        changed, why = self.build()
        self.assertIsNone(changed)
        self.assertIn("sale/de.json", why)
        self.assertIn("changed on main", why)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), before)

    def test_a_file_main_already_has_is_skipped_not_refused(self):
        # After the pull request merged and before Weblate rebased, its
        # branch still lists files main now holds with the same content.
        self.weblate_commit({"sale/de.json": {"pos.a": "Bezahlen"}, "sale/fr.json": {"pos.a": "Payer"}})
        write(self.repo, "sale/de.json", {"pos.a": "Bezahlen"})
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "merged earlier")
        changed, why = self.build()
        self.assertIs(changed, True, why)
        self.assertEqual(self.head_files(), {"sale/fr.json"})

    def test_a_deleted_translation_file_is_deleted(self):
        self.weblate_commit({}, delete=["sale/de.json"])
        changed, _ = self.build()
        self.assertIs(changed, True)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "sale/de.json")))


class Refusals(Case):
    def refused(self, files, want, **kw):
        self.weblate_commit(dict({"sale/fr.json": {"pos.a": "Payer"}}, **files), **kw)
        before = git(self.repo, "rev-parse", "HEAD")
        changed, why = self.build()
        self.assertIsNone(changed, why)
        self.assertIn(want, why)
        # All or nothing: the good file next to the bad one is not committed.
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), before)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_workflow_file(self):
        self.refused({".github/workflows/w.yml": "name: evil\n"}, ".github/workflows/w.yml")

    def test_new_workflow_file(self):
        self.refused({".github/workflows/new.yml": "name: evil\n"}, ".github/workflows/new.yml")

    def test_tool(self):
        self.refused({"tools/x.py": "print('evil')\n"}, "tools/x.py")

    def test_english(self):
        self.refused({"sale/en.json": {"pos.a": "Evil"}}, "sale/en.json")

    def test_metadata_and_config(self):
        self.refused({"meta/areas.json": {"common": {}, "sale": {}, "tools": {}}}, "meta/areas.json")

    def test_ledger_and_published(self):
        self.refused({"live-bundles/de.json": {"schema": 1}}, "live-bundles/de.json")

    def test_unknown_component(self):
        self.refused({"newarea/de.json": {"a": "b"}}, "newarea/de.json")

    def test_surface_without_english_on_main(self):
        self.refused({"cloud-admin/de.json": {"a": "b"}}, "cloud-admin/de.json")

    def test_code_folder_named_as_an_area_on_weblates_branch(self):
        # The known components come from main, never from Weblate's branch.
        self.refused({"meta/areas.json": {"common": {}, "sale": {}, "tests": {}}, "tests/de.json": {"a": "b"}},
                     "tests/de.json")

    def test_nested_path(self):
        self.refused({"sale/sub/de.json": {"a": "b"}}, "sale/sub/de.json")

    def test_not_a_language_code(self):
        self.refused({"sale/deutsch.json": {"a": "b"}}, "sale/deutsch.json")
        self.setUp()
        self.refused({"sale/de.yml": "a: b\n"}, "sale/de.yml")

    def test_not_a_flat_string_map(self):
        self.refused({"sale/de.json": {"pos.a": {"nested": "x"}}}, "sale/de.json")
        self.setUp()
        self.refused({"sale/de.json": "[1, 2]\n"}, "sale/de.json")
        self.setUp()
        self.refused({"sale/de.json": "{not json"}, "sale/de.json")

    def test_symlink(self):
        git(self.repo, "checkout", "-q", "weblate")
        os.symlink("../tools/x.py", os.path.join(self.repo, "sale/fr.json"))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "link")
        git(self.repo, "checkout", "-q", "main")
        changed, why = self.build()
        self.assertIsNone(changed)
        self.assertIn("sale/fr.json", why)

    def test_executable_file(self):
        git(self.repo, "checkout", "-q", "weblate")
        write(self.repo, "sale/fr.json", {"pos.a": "Payer"})
        os.chmod(os.path.join(self.repo, "sale/fr.json"), 0o755)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "exec")
        git(self.repo, "checkout", "-q", "main")
        changed, why = self.build()
        self.assertIsNone(changed)
        self.assertIn("sale/fr.json", why)

    def test_unrelated_history(self):
        git(self.repo, "checkout", "-q", "--orphan", "other")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "orphan")
        git(self.repo, "checkout", "-q", "-f", "main")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(wp.Refused):
            wp.build(self.repo, "main", "other")

    def test_dirty_or_wrong_checkout(self):
        self.weblate_commit({"sale/fr.json": {"pos.a": "Payer"}})
        git(self.repo, "checkout", "-q", "weblate")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(wp.Refused):
            wp.build(self.repo, "main", "weblate")


class Cli(Case):
    def test_exit_codes_and_github_output(self):
        out = os.path.join(self.tmp.name, "out")
        env = dict(os.environ, GITHUB_OUTPUT=out, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        cmd = [sys.executable, os.path.join(ROOT, "tools", "weblate_pr.py"), "--repo", self.repo,
               "--main", "main", "--weblate", "weblate"]
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.weblate_commit({"sale/fr.json": {"pos.a": "Payer"}})
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out, encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines()[:2], ["changed=false", "changed=true"])
        git(self.repo, "reset", "-q", "--hard", "main")
        self.weblate_commit({"tools/x.py": "evil\n"})
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("refused", r.stderr)


if __name__ == "__main__":
    unittest.main()
