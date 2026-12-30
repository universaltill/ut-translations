"""weblate_totals.py (ut-docs#6442 part 2): Weblate holds the English that is
on main, area by area. Weblate is a fake in memory; git is a real repo."""

import http.client
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import weblate_totals as W  # noqa: E402
from test_workflow import jobs, read, run_blocks  # noqa: E402

WF = os.path.join(ROOT, ".github", "workflows", "weblate-totals.yml")


class Fake:
    def __init__(self, stats, slugs=None):
        self.stats, self.slugs, self.calls = stats, slugs or sorted(stats), 0

    def list(self, path):
        return [{"slug": s} for s in self.slugs]

    def get(self, path):
        self.calls += 1
        v = self.stats.get(path.split("/")[4])
        return v.pop(0) if isinstance(v, list) and len(v) > 1 else (v[0] if isinstance(v, list) else v)


class Totals(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.repo = t.name
        self.git("init", "-q")
        os.makedirs(os.path.join(self.repo, "meta"))
        self.put("meta/areas.json", {"sale": {}, "staff": {}})
        self.put("sale/en.json", {"a": "A", "b": "B"})
        self.put("staff/en.json", {"c": "C"})
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")

    def git(self, *a):
        return subprocess.run(["git", "-C", self.repo, *a], check=True, stdout=subprocess.PIPE).stdout.decode().strip()

    def put(self, rel, doc):
        p = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump(doc, f)

    def stat(self, area, total, blob=None):
        blob = blob or self.git("rev-parse", f"HEAD:{area}/en.json")
        return {"total": total, "revision": f"{blob},{blob}"}

    def good(self):
        return {"sale": self.stat("sale", 2), "staff": self.stat("staff", 1), "glossary": {"total": 0, "revision": ""}}

    def test_match_is_silent(self):
        self.assertEqual(W.problems(self.repo, "HEAD", Fake(self.good())), [])

    def test_a_missed_key_is_named(self):
        d = dict(self.good(), sale=self.stat("sale", 1))
        self.assertEqual(W.problems(self.repo, "HEAD", Fake(d)), ["sale: Weblate has 1 English texts, main has 2"])

    def test_changed_english_with_the_same_count_is_found(self):
        d = dict(self.good(), staff=self.stat("staff", 1, "0" * 40))
        self.assertEqual(W.problems(self.repo, "HEAD", Fake(d)), ["staff: Weblate holds another version of en.json than main"])

    def test_an_area_missing_in_weblate_is_a_problem(self):
        d = self.good()
        d.pop("staff")
        self.assertEqual(W.problems(self.repo, "HEAD", Fake(d)), ["staff: not a component in Weblate"])

    def test_no_english_statistics_is_a_problem_not_a_pass(self):
        d = dict(self.good(), staff=None)
        self.assertEqual(W.problems(self.repo, "HEAD", Fake(d)), ["staff: Weblate gives no English statistics"])

    def test_no_areas_fails(self):
        self.put("meta/areas.json", {})
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "y")
        with self.assertRaises(W.TotalsError):
            W.problems(self.repo, "HEAD", Fake(self.good()))

    def test_waits_once_for_a_late_rescan(self):
        d = dict(self.good(), sale=[self.stat("sale", 1), self.stat("sale", 2)])
        waits = []
        with redirect_stdout(io.StringIO()):
            rc = W.run(self.repo, lambda: "HEAD", Fake(d), tries=2, wait=600, sleep=waits.append)
        self.assertEqual((rc, waits), (0, [600]))

    def test_still_behind_fails_with_an_error_line(self):
        d = dict(self.good(), sale=self.stat("sale", 1))
        out = io.StringIO()
        with redirect_stdout(out):
            rc = W.run(self.repo, lambda: "HEAD", Fake(d), tries=2, wait=1, sleep=lambda s: None)
        self.assertEqual(rc, 1)
        self.assertIn("::error::sale: Weblate has 1 English texts, main has 2", out.getvalue())


class Retry(unittest.TestCase):
    """A body cut short is retried like a refused connection, and a lasting
    network fault ends in one ::error:: line, not a traceback."""

    def client(self, bodies):
        c = W.RetryClient("https://weblate.invalid")

        class Opener:
            def open(self, req, timeout):
                body = bodies.pop(0)

                class R(io.BytesIO):
                    def read(self, *a):
                        if isinstance(body, Exception):
                            raise body
                        return super().read(*a)
                return R(b"" if isinstance(body, Exception) else body)
        c.opener = Opener()
        return c

    def setUp(self):
        p = mock.patch.object(W.http_retry.time, "sleep")
        p.start()
        self.addCleanup(p.stop)

    def test_a_cut_body_is_read_again(self):
        c = self.client([http.client.IncompleteRead(b"{"), TimeoutError(), b'{"total": 1}'])
        with redirect_stderr(io.StringIO()):
            self.assertEqual(c.get("/api/x/"), {"total": 1})

    def test_a_lasting_fault_is_a_publish_error(self):
        c = self.client([TimeoutError("slow")] * 9)
        with redirect_stderr(io.StringIO()), self.assertRaises(W.pl.PublishError):
            c.get("/api/x/")


class Workflow(unittest.TestCase):
    def test_read_only_no_secret_main_only(self):
        text = read(WF)
        self.assertNotIn("secrets.", text)
        self.assertRegex(text, r"(?m)^permissions: \{\}$")
        job = jobs(text)["check"]
        self.assertEqual(re.findall(r"(?m)^      ([a-z-]+): (read|write)$", job), [("contents", "read")])
        self.assertIn("persist-credentials: false", job)
        self.assertIn("tools/weblate_totals.py", "\n".join(run_blocks(job)))
        self.assertIn("runs-on: ubuntu-latest", job)


if __name__ == "__main__":
    unittest.main()
