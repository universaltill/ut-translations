"""weblate-pr.yml's security shape (ut-docs#6442): code from main only, one
push and it targets the bot branch, the tool and the path gate run before
anything is pushed, no secret, the narrowest token."""

import os
import re
import unittest

from test_workflow import ROOT, jobs, read, run_blocks

WF = os.path.join(ROOT, ".github", "workflows", "weblate-pr.yml")


class WeblatePrWorkflow(unittest.TestCase):
    def setUp(self):
        self.text = read(WF)
        self.job = jobs(self.text)["pr"]
        self.runs = "\n".join(run_blocks(self.job))

    def test_never_triggered_by_a_push(self):
        # A push run takes the workflow file from the pushed branch, and the
        # pushed branch is the one Weblate's deploy key writes.
        on = re.search(r"\non:\n((?:  .*\n|\n)+)", self.text).group(1)
        self.assertEqual(re.findall(r"(?m)^  ([a-z_]+):", on), ["schedule", "workflow_dispatch"])
        self.assertNotIn("pull_request", on)

    def test_code_comes_from_main(self):
        self.assertRegex(self.job, r"uses: actions/checkout@[0-9a-f]{40} # v\S+\n\s+with:\n\s+ref: main\n")
        self.assertEqual(len(re.findall(r"uses: ", self.job)), 1)
        self.assertNotRegex(self.runs, r"git (checkout|switch|merge|rebase|cherry-pick|pull)\b")
        self.assertIn("python3 tools/weblate_pr.py --main origin/main --weblate origin/weblate/translations", self.runs)

    def test_permissions_are_job_level_and_minimal_and_no_secret(self):
        self.assertRegex(self.text, r"\npermissions: \{\}\n")
        perms = re.search(r"\n    permissions:\n((?:      .*\n)+)", self.job).group(1)
        got = dict(line.strip().split(": ") for line in perms.strip().splitlines())
        self.assertEqual(got, {"contents": "write", "pull-requests": "write", "actions": "write"})
        self.assertNotIn("secrets.", self.text)
        self.assertNotIn("environment:", self.text)
        self.assertIn("runs-on: ubuntu-latest", self.job)

    def test_exactly_one_push_and_it_targets_the_bot_branch(self):
        pushes = re.findall(r"(?m)^\s*git push\b[^\n]*", self.runs)
        self.assertEqual(len(pushes), 1, pushes)
        self.assertRegex(pushes[0], r"HEAD:refs/heads/weblate/pr\s*$")
        self.assertNotRegex(self.runs, r"HEAD:(refs/heads/)?main\b")
        # Never Weblate's own branch either: only Weblate writes that one.
        self.assertNotRegex(self.runs, r"git push[^\n]*weblate/translations")

    def test_tool_and_gate_run_before_the_push(self):
        i_tool = self.runs.index("tools/weblate_pr.py")
        i_gate = self.runs.index("git diff --quiet origin/main HEAD -- tools tests .github scripts config meta")
        i_push = self.runs.index("git push")
        self.assertLess(i_tool, i_gate)
        self.assertLess(i_gate, i_push)
        self.assertIn("*/en.json", self.runs)
        self.assertIn("git rev-list --merges origin/main..HEAD", self.runs)

    def test_later_steps_only_run_when_the_tool_made_a_commit(self):
        for name in ("Path gate", "Open the pull request"):
            m = re.search(rf"- name: {name}\n\s+if: (.*)\n", self.job)
            self.assertTrue(m, name)
            self.assertEqual(m.group(1), "steps.build.outputs.changed == 'true'")
        self.assertNotIn("continue-on-error", self.text)

    def test_never_merges_by_itself(self):
        # Weblate's write key can also push the bot branch, so a pull request
        # head can change after this job vetted it: auto-merge would merge
        # whatever is there. A person or a lane merges the vetted commit,
        # whose id the pull request body carries.
        self.assertNotIn("gh pr merge", self.text)
        self.assertNotIn("--auto", self.text)
        step = self.job[self.job.index("- name: Open the pull request"):]
        self.assertIn("$(git rev-parse HEAD)", step)
        self.assertIn("gh workflow run test.yml --ref weblate/pr", step)
        self.assertIn("gh workflow run commit-attribution.yml --ref weblate/pr", step)


if __name__ == "__main__":
    unittest.main()
