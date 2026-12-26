"""Who must approve what (ut-docs#6442). Everything has the owner as code
owner except the data files the bots' pull requests carry: a new file anywhere
else (a root `json.py`, a new folder of code) must never merge without the
owner. Evaluated the way GitHub does it: the last matching rule wins, and a
rule with no owner un-owns."""

import os
import re
import unittest

from test_workflow import ROOT, read, run_blocks


def pattern_regex(pattern):
    """The CODEOWNERS (gitignore-like) patterns this file uses."""
    anchored = pattern.startswith("/") or "/" in pattern.rstrip("/")
    body, folder = pattern.strip("/"), pattern.endswith("/")
    out = ""
    for part in re.split(r"(\*\*/|\*\*|\*)", body):
        out += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}.get(part, re.escape(part))
    # `docs/*` is direct children only; a plain name also covers a folder's content
    tail = "/.*" if folder else ("" if body.endswith("*") and "/" in body else "(?:/.*)?")
    return ("" if anchored else "(?:.*/)?") + out + tail


def owners_of(path):
    got = []
    for line in read(os.path.join(ROOT, ".github", "CODEOWNERS")).splitlines():
        parts = line.split("#")[0].split()
        if parts and re.fullmatch(pattern_regex(parts[0]), path):
            got = parts[1:]
    return got


class Codeowners(unittest.TestCase):
    def test_the_owner_is_asked_for_everything_else(self):
        for path in ("json.py", "README.md", ".gitignore", "newdir/run.py", "newdir/deep/x.json", "x.json",
                     "meta/x.py", "meta/sub/x.json", "staff/x.py", "staff/sub/de.json", "published/x.py",
                     "published/website/x.py", "docs/x.md", "docs/x.json",
                     "staff/a.json/evil.py", "published/x.json/run.sh", "published/website/x.json/run.sh", "setup/x.sh", ".claude/settings.json",
                     ".vscode/tasks.json", "config/bundles.json", "config/surfaces.json", "live-bundles/de.json",
                     "scripts/ci/x.json", "tests/data/x.json", "tools/till_harness/x.json", "tools/x.py",
                     ".github/x.json", ".github/workflows/test.yml", ".github/CODEOWNERS"):
            self.assertEqual(owners_of(path), ["@farshidmirza"], path)

    def test_the_bots_data_needs_no_owner(self):
        for path in ("meta/source.json", "meta/areas.json", "meta/x.json", "staff/en.json", "staff/de.json",
                     "website/pt_BR.json", "published/locales.json", "published/website/de.json",
                     "published/cloud-manage/zh_Hans.json"):
            self.assertEqual(owners_of(path), [], path)

    def test_every_committed_area_file_is_unowned(self):
        areas = [d for d in os.listdir(ROOT) if os.path.isfile(os.path.join(ROOT, d, "en.json"))]
        self.assertIn("website", areas)
        for d in areas:
            for f in os.listdir(os.path.join(ROOT, d)):
                self.assertEqual(owners_of(f"{d}/{f}"), [] if f.endswith(".json") else ["@farshidmirza"], f"{d}/{f}")


class IsolatedPython(unittest.TestCase):
    def test_inline_python_never_imports_from_the_checkout(self):
        # `python3 -c` and `python3 -` put the current folder on sys.path: a
        # merged json.py would run in the job (ut-docs#6442).
        wfdir = os.path.join(ROOT, ".github", "workflows")
        seen = 0
        for fn in sorted(os.listdir(wfdir)):
            for block in run_blocks(read(os.path.join(wfdir, fn))):
                for m in re.finditer(r"\bpython3?((?:[ \t]+-[A-Za-z]*(?![\w-]))*)([ \t]*<<)?", block):
                    flags = m.group(1).split()
                    if "-c" in flags or "-" in flags or m.group(2):
                        seen += 1
                        self.assertIn("-I", flags, f"{fn}: {m.group(0)}")
        self.assertGreaterEqual(seen, 4)


if __name__ == "__main__":
    unittest.main()
