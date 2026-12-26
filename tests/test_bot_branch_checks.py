"""Required checks on the bots' pull requests, and who may write main
(ut-docs#6442).

GitHub does not count a workflow_dispatch run's check runs towards a ruleset's
required checks (docs.github.com, "Troubleshooting required status checks":
"Checks from some workflow jobs are not evaluated"), and a GITHUB_TOKEN pull
request starts no other run without a person's click. So the dispatched runs
report their results as commit statuses, which do count. These tests pin that
reporter and run its script against a fake `gh`."""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

from test_workflow import ROOT, jobs, read, run_blocks

WFDIR = os.path.join(ROOT, ".github", "workflows")
BOT_BRANCHES = ["sync/english", "weblate/pr", "bot/published-locales"]
# workflow -> {required context: env variable holding that job's result}
REPORTERS = {"test.yml": {"unit": "UNIT", "paths": "PATHS_RESULT"}, "commit-attribution.yml": {"authors": "AUTHORS"}}


class Reporter(unittest.TestCase):
    def job(self, wf):
        return jobs(read(os.path.join(WFDIR, wf)))["report"]

    def test_only_on_a_dispatch_of_a_bot_branch(self):
        for wf in REPORTERS:
            cond = re.search(r"^    if: (.*)$", self.job(wf), re.M).group(1)
            self.assertIn("always()", cond)  # a failed check must be reported too
            self.assertIn("github.event_name == 'workflow_dispatch'", cond)
            refs = re.search(r"fromJSON\('(\[.*?\])'\), github\.ref\)", cond).group(1)
            self.assertEqual(re.findall(r'"([^"]+)"', refs), [f"refs/heads/{b}" for b in BOT_BRANCHES])

    def test_holds_statuses_write_only_and_runs_no_repo_code(self):
        for wf in REPORTERS:
            job = self.job(wf)
            self.assertEqual(re.search(r"\n    permissions:\n((?:      .*\n)+)", job).group(1).strip(), "statuses: write")
            self.assertNotRegex(job, r"(?m)^\s*(- )?uses:")
            self.assertNotIn("secrets.", job)
            for block in run_blocks(job):
                self.assertNotIn("${{", block)
            # and no other job of the workflow can write a status
            self.assertEqual(len(re.findall(r"(?m)^ +statuses: write", read(os.path.join(WFDIR, wf)))), 1)

    def test_waits_for_and_reads_every_job_it_reports(self):
        for wf, contexts in REPORTERS.items():
            job = self.job(wf)
            self.assertIn(f"needs: [{', '.join(contexts)}]", job)
            for ctx, env in contexts.items():
                self.assertIn(f"{env}: ${{{{ needs.{ctx}.result }}}}", job)

    def run_script(self, wf, results, gh_exit=0):
        (script,) = run_blocks(self.job(wf))
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "log")
            gh = os.path.join(d, "gh")
            with open(gh, "w") as f:
                f.write(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\nexit {gh_exit}\n')
            os.chmod(gh, os.stat(gh).st_mode | stat.S_IXUSR)
            env = {"PATH": d + os.pathsep + os.environ["PATH"], "REPO": "o/r", "SHA": "a" * 40, "RUN_URL": "https://x/1", "GH_TOKEN": "t"}
            env.update(results)
            r = subprocess.run(["bash", "-c", script], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            calls = read(log).splitlines() if os.path.exists(log) else []
        return r.returncode, calls

    def test_script_reports_success_only_for_success(self):
        for wf, contexts in REPORTERS.items():
            for result in ("success", "failure", "cancelled", "skipped", ""):
                code, calls = self.run_script(wf, {e: result for e in contexts.values()})
                self.assertEqual(code, 0)
                self.assertEqual(len(calls), len(contexts))
                for ctx, call in zip(contexts, calls):
                    self.assertIn("repos/o/r/statuses/" + "a" * 40, call)
                    self.assertIn(f"context={ctx}", call)
                    self.assertIn("state=" + ("success" if result == "success" else "failure"), call)

    def test_one_failed_job_does_not_colour_the_other(self):
        _, calls = self.run_script("test.yml", {"UNIT": "failure", "PATHS_RESULT": "success"})
        self.assertIn("state=failure", calls[0])
        self.assertIn("state=success", calls[1])

    def test_a_status_that_cannot_be_written_fails_the_job(self):
        self.assertNotEqual(self.run_script("commit-attribution.yml", {"AUTHORS": "success"}, gh_exit=1)[0], 0)

    def test_every_bot_that_dispatches_checks_is_covered(self):
        got = set()
        for fn in os.listdir(WFDIR):
            got |= set(re.findall(r"gh workflow run (?:test|commit-attribution)\.yml --ref (\S+)", read(os.path.join(WFDIR, fn))))
        self.assertEqual(got, set(BOT_BRANCHES))


class NothingPushesToMain(unittest.TestCase):
    def test_every_push_targets_a_bot_branch(self):
        allowed = {f"HEAD:refs/heads/{b}" for b in BOT_BRANCHES}
        for fn in sorted(os.listdir(WFDIR)):
            for block in run_blocks(read(os.path.join(WFDIR, fn))):
                for line in block.splitlines():
                    if re.search(r"\bgit push\b", line) and not line.lstrip().startswith("#"):
                        self.assertIn(line.split()[-1], allowed, f"{fn}: {line.strip()}")
                self.assertNotRegex(block, r"/contents/|/git/refs|/merges\b", fn)

    def test_only_the_bot_branch_jobs_hold_contents_write(self):
        holders = {fn for fn in os.listdir(WFDIR)
                   if re.search(r"(?m)^\s+contents: write\s*$", read(os.path.join(WFDIR, fn)))}
        self.assertEqual(holders, {"sync-english.yml", "weblate-pr.yml", "publish-locales.yml"})


GH_FAKE = """import json, os, subprocess, sys
a = sys.argv[1:]
with open(os.environ["LOG"], "a") as f:
    f.write("gh " + " ".join(a) + "\\n")
if a[:2] == ["pr", "list"]:
    print(os.environ["PR"])
elif a[0] == "api":
    doc = os.environ["STATUSES"] if a[1].endswith("/status") else os.environ["RULES"]
    sys.exit(subprocess.run(["jq", "-r", a[a.index("--jq") + 1]], input=doc.encode()).returncode)
"""

GIT_FAKE = """#!/bin/sh
echo "git $*" >> "$LOG"
case "$*" in
  "rev-parse HEAD") echo newhead ;;
  "rev-parse origin/bot/published-locales") echo branchhead ;;
  log*) echo "published locales: refresh" ;;
esac
"""

PY_FAKE = """#!/bin/sh
echo "$CURRENT"
"""

ALL = ["unit", "authors", "paths"]


def statuses(**states):
    return json.dumps({"statuses": [{"context": c, "state": s} for c, s in states.items()]})


def rules(contexts):
    return json.dumps([{"type": "required_status_checks",
                        "parameters": {"required_status_checks": [{"context": c} for c in contexts]}}])


class PublishLocalesPullRequest(unittest.TestCase):
    """The step's script, run against fake gh/git/python3 (real jq)."""

    def run_step(self, pr="7", current="true", changed="true", states=None, required=ALL):
        wf = jobs(read(os.path.join(WFDIR, "publish-locales.yml")))["publish"]
        (script,) = [b for b in run_blocks(wf) if "gh pr list" in b]
        with tempfile.TemporaryDirectory() as d:
            for name, body in (("gh", f"#!{sys.executable}\n{GH_FAKE}"), ("git", GIT_FAKE), ("python3", PY_FAKE)):
                with open(os.path.join(d, name), "w") as f:
                    f.write(body)
                os.chmod(os.path.join(d, name), 0o755)
            log = os.path.join(d, "log")
            env = {"PATH": d + os.pathsep + os.environ["PATH"], "LOG": log, "PR": pr, "CURRENT": current,
                   "CHANGED": changed, "GITHUB_REPOSITORY": "o/r", "GH_TOKEN": "t",
                   "STATUSES": states or statuses(unit="success", authors="success", paths="success"),
                   "RULES": rules(required)}
            r = subprocess.run(["bash", "-c", script], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            calls = read(log) if os.path.exists(log) else ""
        return r.returncode, calls

    def dispatched(self, calls):
        return re.findall(r"gh workflow run (\S+) --ref bot/published-locales", calls)

    def test_a_current_branch_with_green_statuses_is_left_alone(self):
        code, calls = self.run_step()
        self.assertEqual(code, 0, calls)
        self.assertNotIn("git push", calls)
        self.assertEqual(self.dispatched(calls), [])
        self.assertIn("repos/o/r/commits/branchhead/status", calls)
        self.assertIn("gh pr merge 7 --auto --merge --match-head-commit branchhead", calls)

    def test_missing_or_failed_statuses_are_dispatched_again(self):
        for states in (statuses(), statuses(unit="success", authors="success"),
                       statuses(unit="failure", authors="success", paths="success"),
                       statuses(unit="success", authors="error", paths="success")):
            code, calls = self.run_step(states=states)
            self.assertEqual(code, 0, calls)
            self.assertNotIn("git push", calls)
            self.assertEqual(self.dispatched(calls), ["test.yml", "commit-attribution.yml"], states)

    def test_a_new_result_is_pushed_checked_and_auto_merged(self):
        code, calls = self.run_step(current="false")
        self.assertEqual(code, 0, calls)
        self.assertIn("git push --force --quiet origin HEAD:refs/heads/bot/published-locales", calls)
        self.assertEqual(self.dispatched(calls), ["test.yml", "commit-attribution.yml"])
        self.assertIn("gh pr merge 7 --auto --merge --match-head-commit newhead", calls)

    def test_no_auto_merge_unless_all_three_checks_are_required(self):
        for required in ([], ["authors", "paths"], ["unit", "paths"], ["unit", "authors"]):
            code, calls = self.run_step(current="false", required=required)
            self.assertNotEqual(code, 0, required)
            self.assertNotIn("gh pr merge", calls)

    def test_an_unchanged_main_closes_the_pull_request(self):
        code, calls = self.run_step(changed="false")
        self.assertEqual(code, 0)
        self.assertIn("gh pr close 7", calls)
        self.assertNotIn("gh pr merge", calls)


class PathsGateOnThePublishedBranch(unittest.TestCase):
    """test.yml's `paths` script, run in a real repository."""

    def run_gate(self, change, branch="bot/published-locales"):
        (script,) = run_blocks(jobs(read(os.path.join(WFDIR, "test.yml")))["paths"])
        with tempfile.TemporaryDirectory() as d:
            origin, repo = os.path.join(d, "origin.git"), os.path.join(d, "repo")
            env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", RUNNER_TEMP=d,
                       HEAD_REF=branch, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")

            def git(*args, cwd=repo):
                subprocess.run(["git", *args], cwd=cwd, env=env, check=True, stdout=subprocess.DEVNULL)

            git("init", "-q", "--bare", "-b", "main", origin, cwd=d)
            git("init", "-q", "-b", "main", repo, cwd=d)
            shutil.copytree(os.path.join(ROOT, "tools"), os.path.join(repo, "tools"),
                            ignore=shutil.ignore_patterns("__pycache__"))
            os.makedirs(os.path.join(repo, "published"))
            with open(os.path.join(repo, "published", "locales.json"), "w") as f:
                f.write("{}")
            git("add", "-A")
            git("commit", "-qm", "base")
            git("remote", "add", "origin", origin)
            git("push", "-q", "origin", "main")
            git("checkout", "-qb", "work")
            change(repo)
            git("add", "-A")
            git("commit", "-qm", "change")
            return subprocess.run(["bash", "-c", script], cwd=repo, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT).returncode

    @staticmethod
    def put(*paths):
        def change(repo):
            for p in paths:
                full = os.path.join(repo, p)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w") as f:
                    f.write('{"a": "b"}')
        return change

    def test_published_json_passes(self):
        self.assertEqual(self.run_gate(self.put("published/locales.json", "published/website/de.json",
                                                "published/cloud-manage/zh_Hans.json")), 0)

    def test_a_removed_published_file_passes(self):
        self.assertEqual(self.run_gate(lambda r: os.remove(os.path.join(r, "published", "locales.json"))), 0)

    def test_anything_else_fails(self):
        for path in ("json.py", "staff/de.json", "meta/x.json", "published/x.py", "published/website/x.json.py",
                     "published/.hidden/x.json", "x/published/a.json"):
            self.assertNotEqual(self.run_gate(self.put("published/website/de.json", path)), 0, path)

    def test_non_regular_files_fail(self):
        def link(repo):
            os.symlink("../json.py", os.path.join(repo, "published", "de.json"))

        def executable(repo):
            os.chmod(os.path.join(repo, "published", "locales.json"), 0o755)

        self.assertNotEqual(self.run_gate(link), 0)
        self.assertNotEqual(self.run_gate(executable), 0)

    def test_other_branches_are_not_checked(self):
        self.assertEqual(self.run_gate(self.put("json.py"), branch="feature/x"), 0)


if __name__ == "__main__":
    unittest.main()
